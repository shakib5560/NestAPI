from __future__ import annotations

import inspect
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, get_args, get_origin, get_type_hints

from fastapi import APIRouter, Request
from fastapi import params as fastapi_params
from pydantic import BaseModel

from nestapi_framework.common.enums import ContextType, Scope
from nestapi_framework.common.exceptions import ForbiddenException
from nestapi_framework.common.interfaces import (
    ArgumentMetadata,
    CallHandler,
    CanActivate,
    ExceptionFilter,
    ExecutionContext,
    Interceptor,
    PipeTransform,
)
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.core.container import DIContainer
from nestapi_framework.core.module_loader import ModuleRef
from nestapi_framework.decorators._localns import get_captured_localns
from nestapi_framework.decorators.app import get_app_metadata
from nestapi_framework.decorators.controller import get_controller_metadata
from nestapi_framework.decorators.lifecycle import (
    get_catch_metadata,
    get_filters_metadata,
    get_guards_metadata,
    get_interceptors_metadata,
    get_pipes_metadata,
    is_public,
)
from nestapi_framework.decorators.params import ParamResolver, extract_param_resolver
from nestapi_framework.decorators.routes import get_route_metadata

_PATH_PARAM_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::[^}]*)?\}")
SSE_METADATA_KEY = "__nestapi_sse__"


@dataclass(frozen=True, slots=True)
class RegisteredRouteInfo:
    """Diagnostic route metadata exposed to `nestapi routes` and `nestapi doctor`."""

    protocol: str
    methods: tuple[str, ...]
    path: str
    controller: str
    handler: str
    module: str
    guards: tuple[str, ...]
    tags: tuple[str, ...]
    is_public: bool


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


class _FunctionCallHandler(CallHandler):
    """Concrete `CallHandler` wrapping an async callable."""

    __slots__ = ("_fn",)

    def __init__(self, fn: Callable[[], Awaitable[Any]]) -> None:
        self._fn = fn

    async def handle(self) -> Any:
        return await self._fn()


def _resolve_hints_with_extras(
    func: Callable[..., Any],
    controller_cls: type[Any] | None = None,
    module_ref: ModuleRef | None = None,
) -> dict[str, Any]:
    localns = get_captured_localns(
        module_ref.module_cls if module_ref else None,
        controller_cls,
        func,
    )
    try:
        globalns = getattr(sys.modules.get(func.__module__), "__dict__", None)
        return get_type_hints(
            func,
            globalns=globalns,
            localns=localns or None,
            include_extras=True,
        )
    except Exception:
        raw: dict[str, Any] = dict(getattr(func, "__annotations__", {}))
        if localns:
            for k, v in list(raw.items()):
                if isinstance(v, str) and v in localns:
                    raw[k] = localns[v]
        return raw


def _is_request_annotation(ann: Any) -> bool:
    if ann is Request:
        return True
    if isinstance(ann, type) and issubclass(ann, Request):
        return True
    if get_origin(ann) is not None:
        args = get_args(ann)
        if args and isinstance(args[0], type) and issubclass(args[0], Request):
            return True
    return False


def _classify_argument_metadata(
    param_name: str,
    param: inspect.Parameter,
    resolved_ann: Any,
    path_params: set[str],
) -> ArgumentMetadata:
    base_ann = resolved_ann
    extras: tuple[Any, ...] = ()
    if getattr(resolved_ann, "__metadata__", None) is not None:
        args = get_args(resolved_ann)
        if args:
            base_ann = args[0]
        extras = tuple(resolved_ann.__metadata__)

    metatype = base_ann if isinstance(base_ann, type) else None
    candidates = (*extras, param.default)

    if param_name in path_params or any(isinstance(c, fastapi_params.Path) for c in candidates):
        arg_type = "param"
    elif any(isinstance(c, fastapi_params.Header) for c in candidates):
        arg_type = "header"
    elif any(isinstance(c, fastapi_params.Cookie) for c in candidates):
        arg_type = "cookie"
    elif any(isinstance(c, fastapi_params.Depends) for c in candidates):
        arg_type = "custom"
    elif any(isinstance(c, fastapi_params.Body) for c in candidates) or (
        isinstance(metatype, type) and issubclass(metatype, BaseModel)
    ):
        arg_type = "body"
    elif any(isinstance(c, fastapi_params.Query) for c in candidates):
        arg_type = "query"
    else:
        arg_type = "query"

    return ArgumentMetadata(type=arg_type, metatype=metatype, data=param_name)


@dataclass(slots=True)
class _CompiledComponentRef:
    """Boot-analyzed AOP hook reference avoiding per-request DI lookups for singletons."""

    spec: Any
    is_singleton_safe: bool
    is_async_di: bool
    cached_singleton: Any = None


def _compile_component_ref(spec: Any, module_ref: ModuleRef) -> _CompiledComponentRef:
    if not isinstance(spec, type):
        return _CompiledComponentRef(
            spec=spec,
            is_singleton_safe=True,
            is_async_di=False,
            cached_singleton=spec,
        )
    if spec in module_ref.visible_providers:
        b = module_ref.visible_providers[spec]
        return _CompiledComponentRef(
            spec=spec,
            is_singleton_safe=b.effective_scope == Scope.SINGLETON,
            is_async_di=b.is_async,
        )
    plan = module_ref.get_or_compile_plan(spec)
    return _CompiledComponentRef(
        spec=spec,
        is_singleton_safe=plan.is_singleton_safe,
        is_async_di=plan.is_async,
    )


async def _resolve_compiled_ref(
    ref: _CompiledComponentRef,
    container: DIContainer,
    module_ref: ModuleRef,
    request_cache: dict[Any, Any],
) -> Any:
    if ref.cached_singleton is not None:
        return ref.cached_singleton

    cls = ref.spec
    if ref.is_singleton_safe:
        if cls in module_ref.visible_providers:
            inst = (
                await container.aresolve(cls, module_ref, request_cache=request_cache)
                if ref.is_async_di
                else container.resolve(cls, module_ref, request_cache=request_cache)
            )
        else:
            inst = (
                await container.aget_or_create_singleton_component(cls, module_ref)
                if ref.is_async_di
                else container.get_or_create_singleton_component(cls, module_ref)
            )
        ref.cached_singleton = inst
        return inst

    if cls in module_ref.visible_providers:
        return (
            await container.aresolve(cls, module_ref, request_cache=request_cache)
            if ref.is_async_di
            else container.resolve(cls, module_ref, request_cache=request_cache)
        )
    return (
        await container.ainstantiate_class(cls, module_ref, request_cache=request_cache)
        if ref.is_async_di
        else container.instantiate_class(cls, module_ref, request_cache=request_cache)
    )


async def _resolve_component(
    component: type[Any] | Any,
    container: DIContainer,
    module_ref: ModuleRef,
    request_cache: dict[Any, Any],
) -> Any:
    if isinstance(component, type):
        if component in module_ref.visible_providers:
            return await container.aresolve(component, module_ref, request_cache=request_cache)
        return await container.ainstantiate_class(
            component, module_ref, request_cache=request_cache
        )
    return component


def _extract_guard_security(
    guards: Sequence[Any],
) -> list[tuple[str, dict[str, Any]]]:
    schemes: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    for g in guards:
        name: str | None = getattr(g, "openapi_security_name", None)
        scheme: dict[str, Any] | None = getattr(g, "openapi_security_scheme", None)
        if name and scheme and name not in seen:
            seen.add(name)
            schemes.append((name, scheme))
    return schemes


class RouterAdapter:
    """AOT-compiles `@Controller` classes into specialized FastAPI `APIRouter` instances."""

    def __init__(
        self,
        container: DIContainer,
        *,
        global_guards: Sequence[type[CanActivate] | CanActivate] = (),
        global_interceptors: Sequence[type[Interceptor] | Interceptor] = (),
        global_filters: Sequence[type[ExceptionFilter] | ExceptionFilter] = (),
        global_pipes: Sequence[type[PipeTransform] | PipeTransform] = (),
        api_prefix: str = "",
        default_version: str | None = None,
    ) -> None:
        self._container = container
        self._global_guards = tuple(global_guards)
        self._global_interceptors = tuple(global_interceptors)
        self._global_filters = tuple(global_filters)
        self._global_pipes = tuple(global_pipes)
        self._api_prefix = ("/" + api_prefix.strip("/")) if api_prefix.strip("/") else ""
        self._default_version = default_version.strip("/").lstrip("vV") if default_version else None
        self.security_schemes: dict[str, dict[str, Any]] = {}
        self.registered_routes: list[RegisteredRouteInfo] = []
        self.streaming_paths: set[str] = set()

    def build_router(self, controller_cls: type[Any], module_ref: ModuleRef) -> APIRouter:
        """Build an `APIRouter` for `controller_cls` within `module_ref`."""
        ctrl_meta = get_controller_metadata(controller_cls)
        if ctrl_meta is None:
            raise ValueError(
                f"Class '{controller_cls.__name__}' is not decorated with @Controller()."
            )

        app_meta = get_app_metadata(module_ref.module_cls)
        app_prefix = app_meta.prefix if app_meta else ""
        app_tags = app_meta.tags if app_meta else ()
        app_version = app_meta.version if app_meta else None

        effective_version = ctrl_meta.version or app_version or self._default_version
        version_prefix = f"/v{effective_version}" if effective_version else ""
        full_ctrl_prefix = f"{self._api_prefix}{version_prefix}{app_prefix}{ctrl_meta.prefix}"

        merged_tags: list[str] = []
        for t in (*app_tags, *ctrl_meta.tags):
            if t not in merged_tags:
                merged_tags.append(t)

        router = APIRouter(
            prefix=full_ctrl_prefix,
            tags=merged_tags if merged_tags else None,  # type: ignore[arg-type]
        )

        ctrl_guards = get_guards_metadata(controller_cls)
        ctrl_interceptors = get_interceptors_metadata(controller_cls)
        ctrl_filters = get_filters_metadata(controller_cls)
        ctrl_pipes = get_pipes_metadata(controller_cls)
        ctrl_is_public = is_public(controller_cls)

        for attr_name in dir(controller_cls):
            if attr_name.startswith("__"):
                continue
            raw_attr = getattr(controller_cls, attr_name)
            if not callable(raw_attr):
                continue
            route_meta = get_route_metadata(raw_attr)
            sse_meta = getattr(raw_attr, SSE_METADATA_KEY, None)
            if route_meta is None and sse_meta is None:
                continue

            if sse_meta is not None:
                route_path = sse_meta.path or ("" if full_ctrl_prefix else "/")
                full_path = f"{full_ctrl_prefix}{route_path}" or "/"
                self.streaming_paths.add(full_path)
                methods_list = ["GET"]
                route_is_public = ctrl_is_public or is_public(raw_attr)
                endpoint, active_guards = self._create_endpoint(
                    controller_cls=controller_cls,
                    method_name=attr_name,
                    method=raw_attr,
                    module_ref=module_ref,
                    full_route_path=full_path,
                    ctrl_guards=ctrl_guards,
                    ctrl_interceptors=ctrl_interceptors,
                    ctrl_filters=ctrl_filters,
                    ctrl_pipes=ctrl_pipes,
                    is_sse=True,
                    sse_wrapper=sse_meta.wrap_generator,
                )
                add_route_kwargs: dict[str, Any] = dict(sse_meta.fastapi_kwargs)
                if sse_meta.summary is not None:
                    add_route_kwargs["summary"] = sse_meta.summary
                if sse_meta.description is not None:
                    add_route_kwargs["description"] = sse_meta.description
                if sse_meta.tags is not None:
                    add_route_kwargs["tags"] = list(sse_meta.tags)
                protocol_label = "SSE"
            else:
                assert route_meta is not None
                route_path = route_meta.path or ("" if full_ctrl_prefix else "/")
                full_path = f"{full_ctrl_prefix}{route_path}" or "/"
                methods_list = [route_meta.method.value]
                route_is_public = ctrl_is_public or is_public(raw_attr)
                endpoint, active_guards = self._create_endpoint(
                    controller_cls=controller_cls,
                    method_name=attr_name,
                    method=raw_attr,
                    module_ref=module_ref,
                    full_route_path=full_path,
                    ctrl_guards=ctrl_guards,
                    ctrl_interceptors=ctrl_interceptors,
                    ctrl_filters=ctrl_filters,
                    ctrl_pipes=ctrl_pipes,
                )
                add_route_kwargs = dict(route_meta.fastapi_kwargs)
                if route_meta.status_code is not None:
                    add_route_kwargs["status_code"] = route_meta.status_code
                if route_meta.response_model is not None:
                    add_route_kwargs["response_model"] = route_meta.response_model
                if route_meta.summary is not None:
                    add_route_kwargs["summary"] = route_meta.summary
                if route_meta.description is not None:
                    add_route_kwargs["description"] = route_meta.description
                if route_meta.tags is not None:
                    add_route_kwargs["tags"] = list(route_meta.tags)
                protocol_label = "HTTP"

            # Wire OpenAPI security schemes automatically from active guards
            if not route_is_public:
                sec_entries = _extract_guard_security(active_guards)
                if sec_entries:
                    sec_reqs: list[dict[str, list[str]]] = []
                    for s_name, s_scheme in sec_entries:
                        self.security_schemes[s_name] = s_scheme
                        sec_reqs.append({s_name: []})
                    existing_extra = dict(add_route_kwargs.get("openapi_extra") or {})
                    existing_extra.setdefault("security", sec_reqs)
                    add_route_kwargs["openapi_extra"] = existing_extra

            router.add_api_route(
                path=route_path,
                endpoint=endpoint,
                methods=methods_list,
                name=attr_name,
                **add_route_kwargs,
            )

            guard_names = tuple(
                g.__name__ if isinstance(g, type) else type(g).__name__ for g in active_guards
            )
            route_tags = tuple(add_route_kwargs.get("tags") or merged_tags)
            self.registered_routes.append(
                RegisteredRouteInfo(
                    protocol=protocol_label,
                    methods=tuple(methods_list),
                    path=full_path,
                    controller=controller_cls.__name__,
                    handler=attr_name,
                    module=module_ref.name,
                    guards=guard_names,
                    tags=route_tags,
                    is_public=route_is_public,
                )
            )

        return router

    def _create_endpoint(
        self,
        *,
        controller_cls: type[Any],
        method_name: str,
        method: Callable[..., Any],
        module_ref: ModuleRef,
        full_route_path: str,
        ctrl_guards: tuple[type[CanActivate] | CanActivate, ...],
        ctrl_interceptors: tuple[type[Interceptor] | Interceptor, ...],
        ctrl_filters: tuple[type[ExceptionFilter] | ExceptionFilter, ...],
        ctrl_pipes: tuple[type[PipeTransform] | PipeTransform, ...] = (),
        is_sse: bool = False,
        sse_wrapper: Callable[[Any, Request], Any] | None = None,
    ) -> tuple[Callable[..., Awaitable[Any]], tuple[Any, ...]]:
        sig = inspect.signature(method)
        hints = _resolve_hints_with_extras(method, controller_cls, module_ref)
        path_param_names = set(_PATH_PARAM_RE.findall(full_route_path))

        new_params: list[inspect.Parameter] = []
        new_annotations: dict[str, Any] = {}
        user_request_param: str | None = None
        compiled_arg_metas: list[tuple[str, ArgumentMetadata]] = []
        compiled_param_resolvers: list[tuple[str, ParamResolver]] = []

        for param_name, param in sig.parameters.items():
            if param_name == "self":
                continue
            resolved_ann = hints.get(param_name, param.annotation)
            param_resolver = extract_param_resolver(resolved_ann)
            if param_resolver is not None:
                compiled_param_resolvers.append((param_name, param_resolver))
                base_for_pipe = (
                    get_args(resolved_ann)[0]
                    if getattr(resolved_ann, "__metadata__", None) is not None
                    and get_args(resolved_ann)
                    else None
                )
                metatype = base_for_pipe if isinstance(base_for_pipe, type) else None
                compiled_arg_metas.append(
                    (
                        param_name,
                        ArgumentMetadata(type="custom", metatype=metatype, data=param_name),
                    )
                )
                continue

            if _is_request_annotation(resolved_ann):
                user_request_param = param_name
            else:
                compiled_arg_metas.append(
                    (
                        param_name,
                        _classify_argument_metadata(
                            param_name, param, resolved_ann, path_param_names
                        ),
                    )
                )
            new_params.append(param.replace(annotation=resolved_ann))
            if resolved_ann is not inspect.Parameter.empty:
                new_annotations[param_name] = resolved_ann

        return_ann = hints.get("return", sig.return_annotation)
        if return_ann is not inspect.Signature.empty and not is_sse:
            new_annotations["return"] = return_ann

        method_guards = get_guards_metadata(method)
        method_interceptors = get_interceptors_metadata(method)
        method_filters = get_filters_metadata(method)
        method_pipes = get_pipes_metadata(method)

        all_guards = (*self._global_guards, *ctrl_guards, *method_guards)
        all_interceptors = (
            *self._global_interceptors,
            *ctrl_interceptors,
            *method_interceptors,
        )
        # Most specific filters run first (method -> controller -> global)
        all_filters = (*method_filters, *ctrl_filters, *self._global_filters)
        all_pipes = (*self._global_pipes, *ctrl_pipes, *method_pipes)

        ctrl_plan = module_ref.get_or_compile_plan(controller_cls)
        container = self._container
        is_coro_method = inspect.iscoroutinefunction(method)

        # --- TIER 0: Zero-Overhead Compiled Fast Path --------------------------
        has_aop = bool(
            all_guards
            or all_interceptors
            or all_filters
            or all_pipes
            or compiled_param_resolvers
            or is_sse
        )
        if not has_aop and ctrl_plan.is_singleton_safe and not ctrl_plan.is_async:
            cached_bound: Callable[..., Any] | None = None

            if is_coro_method:

                async def tier0_async_endpoint(**kwargs: Any) -> Any:
                    nonlocal cached_bound
                    if cached_bound is None:
                        inst = container.get_or_create_singleton_component(
                            controller_cls, module_ref
                        )
                        cached_bound = getattr(inst, method_name)
                    return await cached_bound(**kwargs)

                endpoint_fn = tier0_async_endpoint
            else:

                async def tier0_sync_endpoint(**kwargs: Any) -> Any:
                    nonlocal cached_bound
                    if cached_bound is None:
                        inst = container.get_or_create_singleton_component(
                            controller_cls, module_ref
                        )
                        cached_bound = getattr(inst, method_name)
                    res = cached_bound(**kwargs)
                    return await res if inspect.isawaitable(res) else res

                endpoint_fn = tier0_sync_endpoint

            endpoint_fn.__name__ = method.__name__
            endpoint_fn.__doc__ = method.__doc__
            endpoint_fn.__module__ = method.__module__
            endpoint_fn.__annotations__ = new_annotations
            endpoint_fn.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
                parameters=new_params,
                return_annotation=return_ann if not is_sse else inspect.Signature.empty,
            )
            return endpoint_fn, all_guards

        # --- TIER 1: Pre-Compiled AOP Pipeline Path ----------------------------
        inject_hidden_request = user_request_param is None
        if inject_hidden_request:
            new_params.append(
                inspect.Parameter(
                    "__nest_request",
                    inspect.Parameter.KEYWORD_ONLY,
                    annotation=Request,
                )
            )
            new_annotations["__nest_request"] = Request

        guard_refs = tuple(_compile_component_ref(g, module_ref) for g in all_guards)
        interceptor_refs = tuple(
            _compile_component_ref(ic, module_ref) for ic in reversed(all_interceptors)
        )
        filter_refs = tuple(_compile_component_ref(f, module_ref) for f in all_filters)
        pipe_refs = tuple(_compile_component_ref(p, module_ref) for p in all_pipes)
        arg_metas_tuple = tuple(compiled_arg_metas)
        param_resolvers_tuple = tuple(compiled_param_resolvers)
        ctx_type_val = ContextType.SSE.value if is_sse else ContextType.HTTP.value

        cached_ctrl_inst: Any = None
        ctrl_is_singleton = ctrl_plan.is_singleton_safe
        ctrl_is_async = ctrl_plan.is_async

        async def tier1_endpoint(**kwargs: Any) -> Any:
            nonlocal cached_ctrl_inst
            if inject_hidden_request:
                request: Request = kwargs.pop("__nest_request")
            else:
                assert user_request_param is not None
                request = kwargs[user_request_param]

            req_cache = RequestContext.get_request_cache()
            if req_cache is None:
                req_cache = {}

            context = ExecutionContext(
                request=request,
                handler=method,
                controller_cls=controller_cls,
                kwargs=kwargs,
                context_type=ctx_type_val,
            )

            try:
                # 1. Execute Guards
                for g_ref in guard_refs:
                    guard = await _resolve_compiled_ref(g_ref, container, module_ref, req_cache)
                    allowed = await _maybe_await(guard.can_activate(context))
                    if not allowed:
                        raise ForbiddenException("Forbidden resource")

                # 2. Resolve Controller (O(1) cached singleton when singleton-safe)
                if ctrl_is_singleton:
                    if cached_ctrl_inst is None:
                        cached_ctrl_inst = (
                            await container.aget_or_create_singleton_component(
                                controller_cls, module_ref
                            )
                            if ctrl_is_async
                            else container.get_or_create_singleton_component(
                                controller_cls, module_ref
                            )
                        )
                    controller_instance = cached_ctrl_inst
                else:
                    controller_instance = (
                        await container.ainstantiate_class(
                            controller_cls, module_ref, request_cache=req_cache
                        )
                        if ctrl_is_async
                        else container.instantiate_class(
                            controller_cls, module_ref, request_cache=req_cache
                        )
                    )

                bound_method = getattr(controller_instance, method_name)

                async def invoke_handler() -> Any:
                    call_kwargs = dict(kwargs) if (param_resolvers_tuple or pipe_refs) else kwargs
                    if param_resolvers_tuple:
                        for p_name, p_res in param_resolvers_tuple:
                            call_kwargs[p_name] = await p_res.resolve(context)

                    if pipe_refs:
                        resolved_pipes = [
                            await _resolve_compiled_ref(p_ref, container, module_ref, req_cache)
                            for p_ref in pipe_refs
                        ]
                        for p_name, meta in arg_metas_tuple:
                            if p_name not in call_kwargs:
                                continue
                            current_val = call_kwargs[p_name]
                            for pipe in resolved_pipes:
                                current_val = await _maybe_await(pipe.transform(current_val, meta))
                            call_kwargs[p_name] = current_val

                    raw_out = bound_method(**call_kwargs)
                    result = await raw_out if inspect.isawaitable(raw_out) else raw_out
                    if is_sse and sse_wrapper is not None:
                        return sse_wrapper(result, request)
                    return result

                if not interceptor_refs:
                    return await invoke_handler()

                next_handler: CallHandler = _FunctionCallHandler(invoke_handler)
                for ic_ref in interceptor_refs:
                    interceptor = await _resolve_compiled_ref(
                        ic_ref, container, module_ref, req_cache
                    )
                    current_next = next_handler

                    async def call_interceptor(
                        ic: Interceptor = interceptor,
                        nh: CallHandler = current_next,
                    ) -> Any:
                        return await _maybe_await(ic.intercept(context, nh))

                    next_handler = _FunctionCallHandler(call_interceptor)

                return await next_handler.handle()

            except Exception as exc:
                for f_ref in filter_refs:
                    flt = await _resolve_compiled_ref(f_ref, container, module_ref, req_cache)
                    caught_types = get_catch_metadata(type(flt))
                    if isinstance(exc, caught_types):
                        return await _maybe_await(flt.catch(exc, context))
                raise

        tier1_endpoint.__name__ = method.__name__
        tier1_endpoint.__doc__ = method.__doc__
        tier1_endpoint.__module__ = method.__module__
        tier1_endpoint.__annotations__ = new_annotations
        tier1_endpoint.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
            parameters=new_params,
            return_annotation=return_ann if not is_sse else inspect.Signature.empty,
        )
        return tier1_endpoint, all_guards
