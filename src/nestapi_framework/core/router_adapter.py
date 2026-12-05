from __future__ import annotations

import inspect
import sys
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, get_type_hints

from fastapi import APIRouter, Request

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
from nestapi_framework.core.container import DIContainer
from nestapi_framework.core.module_loader import ModuleRef
from nestapi_framework.decorators.controller import get_controller_metadata
from nestapi_framework.decorators.lifecycle import (
    get_catch_metadata,
    get_filters_metadata,
    get_guards_metadata,
    get_interceptors_metadata,
    get_pipes_metadata,
)
from nestapi_framework.decorators.routes import get_route_metadata


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


class _FunctionCallHandler(CallHandler):
    """Concrete `CallHandler` wrapping an async callable."""

    def __init__(self, fn: Callable[[], Awaitable[Any]]) -> None:
        self._fn = fn

    async def handle(self) -> Any:
        return await self._fn()


def _resolve_hints_with_extras(func: Callable[..., Any]) -> dict[str, Any]:
    try:
        globalns = getattr(sys.modules.get(func.__module__), "__dict__", None)
        return get_type_hints(func, globalns=globalns, include_extras=True)
    except Exception:
        raw: dict[str, Any] = getattr(func, "__annotations__", {})
        return dict(raw)


def _resolve_component(
    component: type[Any] | Any,
    container: DIContainer,
    module_ref: ModuleRef,
    request_cache: dict[Any, Any],
) -> Any:
    if isinstance(component, type):
        if component in module_ref.visible_providers:
            return container.resolve(component, module_ref, request_cache=request_cache)
        return container.instantiate_class(component, module_ref, request_cache=request_cache)
    return component


class RouterAdapter:
    """Converts `@Controller` classes into FastAPI `APIRouter` instances."""

    def __init__(
        self,
        container: DIContainer,
        *,
        global_guards: Sequence[type[CanActivate] | CanActivate] = (),
        global_interceptors: Sequence[type[Interceptor] | Interceptor] = (),
        global_filters: Sequence[type[ExceptionFilter] | ExceptionFilter] = (),
        global_pipes: Sequence[type[PipeTransform] | PipeTransform] = (),
    ) -> None:
        self._container = container
        self._global_guards = global_guards
        self._global_interceptors = global_interceptors
        self._global_filters = global_filters
        self._global_pipes = global_pipes

    def build_router(self, controller_cls: type[Any], module_ref: ModuleRef) -> APIRouter:
        """Build an `APIRouter` for `controller_cls` within `module_ref`."""
        ctrl_meta = get_controller_metadata(controller_cls)
        if ctrl_meta is None:
            raise ValueError(
                f"Class '{controller_cls.__name__}' is not decorated with @Controller()."
            )

        router = APIRouter(
            prefix=ctrl_meta.prefix,
            tags=list(ctrl_meta.tags) if ctrl_meta.tags else None,
        )

        ctrl_guards = get_guards_metadata(controller_cls)
        ctrl_interceptors = get_interceptors_metadata(controller_cls)
        ctrl_filters = get_filters_metadata(controller_cls)
        ctrl_pipes = get_pipes_metadata(controller_cls)

        for attr_name in dir(controller_cls):
            if attr_name.startswith("__"):
                continue
            raw_attr = getattr(controller_cls, attr_name)
            if not callable(raw_attr):
                continue
            route_meta = get_route_metadata(raw_attr)
            if route_meta is None:
                continue

            endpoint = self._create_endpoint(
                controller_cls=controller_cls,
                method_name=attr_name,
                method=raw_attr,
                module_ref=module_ref,
                ctrl_guards=ctrl_guards,
                ctrl_interceptors=ctrl_interceptors,
                ctrl_filters=ctrl_filters,
                ctrl_pipes=ctrl_pipes,
            )

            add_route_kwargs: dict[str, Any] = dict(route_meta.fastapi_kwargs)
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

            route_path = route_meta.path or ("" if ctrl_meta.prefix else "/")
            router.add_api_route(
                path=route_path,
                endpoint=endpoint,
                methods=[route_meta.method.value],
                name=attr_name,
                **add_route_kwargs,
            )

        return router

    def _create_endpoint(
        self,
        *,
        controller_cls: type[Any],
        method_name: str,
        method: Callable[..., Any],
        module_ref: ModuleRef,
        ctrl_guards: tuple[type[CanActivate] | CanActivate, ...],
        ctrl_interceptors: tuple[type[Interceptor] | Interceptor, ...],
        ctrl_filters: tuple[type[ExceptionFilter] | ExceptionFilter, ...],
        ctrl_pipes: tuple[type[PipeTransform] | PipeTransform, ...] = (),
    ) -> Callable[..., Awaitable[Any]]:
        sig = inspect.signature(method)
        hints = _resolve_hints_with_extras(method)

        new_params: list[inspect.Parameter] = []
        new_annotations: dict[str, Any] = {}
        user_request_param: str | None = None

        for param_name, param in sig.parameters.items():
            if param_name == "self":
                continue
            resolved_ann = hints.get(param_name, param.annotation)
            if resolved_ann is Request:
                user_request_param = param_name
            new_params.append(param.replace(annotation=resolved_ann))
            if resolved_ann is not inspect.Parameter.empty:
                new_annotations[param_name] = resolved_ann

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

        return_ann = hints.get("return", sig.return_annotation)
        if return_ann is not inspect.Signature.empty:
            new_annotations["return"] = return_ann

        method_guards = get_guards_metadata(method)
        method_interceptors = get_interceptors_metadata(method)
        method_filters = get_filters_metadata(method)
        method_pipes = get_pipes_metadata(method)

        container = self._container
        global_guards = self._global_guards
        global_interceptors = self._global_interceptors
        global_filters = self._global_filters
        global_pipes = self._global_pipes

        async def endpoint(**kwargs: Any) -> Any:
            all_guards = (*global_guards, *ctrl_guards, *method_guards)
            all_interceptors = (*global_interceptors, *ctrl_interceptors, *method_interceptors)
            # Most specific filters run first (method -> controller -> global)
            all_filters = (*method_filters, *ctrl_filters, *global_filters)
            all_pipes = (*global_pipes, *ctrl_pipes, *method_pipes)
            if inject_hidden_request:
                request: Request = kwargs.pop("__nest_request")
            else:
                assert user_request_param is not None
                request = kwargs[user_request_param]

            request_cache: dict[Any, Any] = {}
            context = ExecutionContext(
                request=request,
                handler=method,
                controller_cls=controller_cls,
                kwargs=kwargs,
            )

            try:
                # 1. Execute Guards
                for guard_spec in all_guards:
                    guard = _resolve_component(guard_spec, container, module_ref, request_cache)
                    allowed = await _maybe_await(guard.can_activate(context))
                    if not allowed:
                        raise ForbiddenException("Forbidden resource")

                # 2. Instantiate Controller & Execute Interceptors -> Handler
                controller_instance = container.instantiate_class(
                    controller_cls,
                    module_ref,
                    request_cache=request_cache,
                )
                bound_method = getattr(controller_instance, method_name)

                async def invoke_handler() -> Any:
                    if all_pipes:
                        transformed_kwargs = dict(kwargs)
                        for param_name, val in kwargs.items():
                            if param_name == user_request_param:
                                continue
                            ann = new_annotations.get(param_name)
                            metatype = ann if isinstance(ann, type) else None
                            meta = ArgumentMetadata(
                                type="param", metatype=metatype, data=param_name
                            )
                            current_val = val
                            for pipe_spec in all_pipes:
                                pipe = _resolve_component(
                                    pipe_spec, container, module_ref, request_cache
                                )
                                current_val = await _maybe_await(
                                    pipe.transform(current_val, meta)
                                )
                            transformed_kwargs[param_name] = current_val
                        return await _maybe_await(bound_method(**transformed_kwargs))
                    return await _maybe_await(bound_method(**kwargs))

                next_handler: CallHandler = _FunctionCallHandler(invoke_handler)

                for interceptor_spec in reversed(all_interceptors):
                    interceptor = _resolve_component(
                        interceptor_spec, container, module_ref, request_cache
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
                for filter_spec in all_filters:
                    flt = _resolve_component(filter_spec, container, module_ref, request_cache)
                    caught_types = get_catch_metadata(type(flt))
                    if isinstance(exc, caught_types):
                        return await _maybe_await(flt.catch(exc, context))
                raise

        endpoint.__name__ = method.__name__
        endpoint.__doc__ = method.__doc__
        endpoint.__module__ = method.__module__
        endpoint.__annotations__ = new_annotations
        endpoint.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
            parameters=new_params, return_annotation=return_ann
        )
        return endpoint
