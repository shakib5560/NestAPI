from __future__ import annotations

import importlib
import inspect
import pkgutil
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import BaseRoute

from nestapi_framework.common.exceptions import HttpException, NestAPIException
from nestapi_framework.common.interfaces import (
    CanActivate,
    DynamicModule,
    ExceptionFilter,
    ExecutionContext,
    Interceptor,
    MiddlewareConsumer,
    MiddlewareSpec,
    PipeTransform,
)
from nestapi_framework.common.lifecycle import (
    BeforeApplicationShutdown,
    OnApplicationBootstrap,
    OnApplicationShutdown,
    OnModuleDestroy,
    OnModuleInit,
)
from nestapi_framework.concurrency.context import (
    RequestContext,
    RequestContextMiddleware,
    set_default_app_container,
)
from nestapi_framework.core.container import DIContainer
from nestapi_framework.core.middleware import PureASGIMiddlewareEngine, compile_middleware_rules
from nestapi_framework.core.module_loader import ModuleLoader, ModuleRef
from nestapi_framework.core.router_adapter import (
    RegisteredRouteInfo,
    RouterAdapter,
    _maybe_await,
    _resolve_component,
)
from nestapi_framework.decorators.app import get_app_metadata, is_app
from nestapi_framework.decorators.lifecycle import get_catch_metadata
from nestapi_framework.decorators.module import Module, get_module_metadata


def _resolve_default_response_class(fast_json: bool) -> type[Any]:
    if fast_json:
        try:
            import orjson  # type: ignore[import-not-found]  # noqa: F401
            from fastapi.responses import ORJSONResponse

            return ORJSONResponse
        except ImportError:
            return JSONResponse
    return JSONResponse


class Application:
    """Wrapper around a FastAPI application managed by NestAPI's AOT-compiled IoC container."""

    def __init__(
        self,
        fastapi_app: FastAPI,
        container: DIContainer,
        modules: list[ModuleRef],
        root_module_ref: ModuleRef,
        *,
        api_prefix: str = "",
        default_version: str | None = None,
    ) -> None:
        self._fastapi_app = fastapi_app
        self._container = container
        self._modules = modules
        self._root_module_ref = root_module_ref
        self._api_prefix = api_prefix
        self._default_version = default_version
        self._global_guards: list[type[CanActivate] | CanActivate] = []
        self._global_interceptors: list[type[Interceptor] | Interceptor] = []
        self._global_filters: list[type[ExceptionFilter] | ExceptionFilter] = []
        self._global_pipes: list[type[PipeTransform] | PipeTransform] = []
        self._mounted_routes: list[BaseRoute] = []
        self._registered_routes: list[RegisteredRouteInfo] = []
        self._security_schemes: dict[str, dict[str, Any]] = {}
        self._streaming_paths: set[str] = set()
        set_default_app_container(container, root_module_ref)

    @property
    def container(self) -> DIContainer:
        """Return the active `DIContainer`."""
        return self._container

    @property
    def modules(self) -> list[ModuleRef]:
        """Return all loaded `ModuleRef` instances in topological order."""
        return list(self._modules)

    @property
    def registered_routes(self) -> tuple[RegisteredRouteInfo, ...]:
        """Return diagnostic metadata for all mounted HTTP, SSE, and WebSocket routes."""
        return tuple(self._registered_routes)

    def get_fastapi_instance(self) -> FastAPI:
        """Return the underlying `FastAPI` instance as an escape hatch."""
        return self._fastapi_app

    def _mount_or_rebuild_routes(self) -> None:
        """Compile (or re-compile) all HTTP controllers, SSE streams, and WebSocket gateways."""
        if self._mounted_routes:
            mounted_ids = {id(r) for r in self._mounted_routes}
            self._fastapi_app.router.routes[:] = [
                r for r in self._fastapi_app.router.routes if id(r) not in mounted_ids
            ]
            self._mounted_routes.clear()

        self._streaming_paths.clear()
        adapter = RouterAdapter(
            container=self._container,
            global_guards=self._global_guards,
            global_interceptors=self._global_interceptors,
            global_filters=self._global_filters,
            global_pipes=self._global_pipes,
            api_prefix=self._api_prefix,
            default_version=self._default_version,
        )

        before_count = len(self._fastapi_app.router.routes)
        for mod_ref in self._modules:
            for ctrl_cls in mod_ref.metadata.controllers:
                router = adapter.build_router(ctrl_cls, mod_ref)
                self._fastapi_app.include_router(router)

        # Mount any @WebSocketGateway classes registered in module gateways or providers
        try:
            ws_mod: Any = importlib.import_module("nestapi_framework.websockets.gateway")
            is_websocket_gateway = ws_mod.is_websocket_gateway
            mount_websocket_gateway = ws_mod.mount_websocket_gateway

            for mod_ref in self._modules:
                gw_candidates: list[type[Any]] = list(mod_ref.metadata.gateways)
                for tok in mod_ref.own_providers:
                    if (
                        isinstance(tok, type)
                        and is_websocket_gateway(tok)
                        and tok not in gw_candidates
                    ):
                        gw_candidates.append(tok)
                for gw_cls in gw_candidates:
                    ws_info = mount_websocket_gateway(
                        self._fastapi_app,
                        gw_cls,
                        mod_ref,
                        self._container,
                        global_guards=self._global_guards,
                        global_interceptors=self._global_interceptors,
                        global_filters=self._global_filters,
                        global_pipes=self._global_pipes,
                    )
                    adapter.registered_routes.append(ws_info)
        except ImportError:
            pass

        self._mounted_routes = list(self._fastapi_app.router.routes[before_count:])
        self._registered_routes = list(adapter.registered_routes)
        self._security_schemes = dict(adapter.security_schemes)
        self._streaming_paths.update(adapter.streaming_paths)
        self._fastapi_app.openapi_schema = None

    def use_global_guards(self, *guards: type[CanActivate] | CanActivate) -> Application:
        """Register guards applied to every route in the application."""
        self._global_guards.extend(guards)
        self._mount_or_rebuild_routes()
        return self

    def use_global_interceptors(
        self, *interceptors: type[Interceptor] | Interceptor
    ) -> Application:
        """Register interceptors applied to every route in the application."""
        self._global_interceptors.extend(interceptors)
        self._mount_or_rebuild_routes()
        return self

    def use_global_filters(self, *filters: type[ExceptionFilter] | ExceptionFilter) -> Application:
        """Register exception filters applied to every route in the application."""
        self._global_filters.extend(filters)
        self._mount_or_rebuild_routes()
        return self

    def use_global_pipes(self, *pipes: type[PipeTransform] | PipeTransform) -> Application:
        """Register pipes applied to every route in the application."""
        self._global_pipes.extend(pipes)
        self._mount_or_rebuild_routes()
        return self

    def resolve(self, token: Any, module_cls: Any | None = None) -> Any:
        """Synchronously resolve a provider token from the root module (or a specified module)."""
        target_ref = self._find_module_ref(module_cls)
        return self._container.resolve(token, target_ref)

    async def aresolve(self, token: Any, module_cls: Any | None = None) -> Any:
        """Asynchronously resolve a provider token (supports `async def` `FactoryProvider`s)."""
        target_ref = self._find_module_ref(module_cls)
        return await self._container.aresolve(token, target_ref)

    def _find_module_ref(self, module_cls: Any | None) -> ModuleRef:
        if module_cls is None:
            return self._root_module_ref
        for mod in self._modules:
            if mod.module_cls is module_cls:
                return mod
        return self._root_module_ref

    def run(
        self,
        host: str = "127.0.0.1",
        port: int = 8000,
        **uvicorn_kwargs: Any,
    ) -> None:
        """Start the Uvicorn ASGI server."""
        uvicorn.run(self._fastapi_app, host=host, port=port, **uvicorn_kwargs)


class AppFactory:
    """Factory responsible for AOT-compiling the NestAPI module graph and booting FastAPI."""

    @staticmethod
    def create(
        root_module: Any,
        *,
        title: str = "NestAPI Application",
        version: str = "3.0.0",
        strict_scopes: bool = False,
        api_prefix: str = "",
        default_version: str | None = None,
        fast_json: bool = False,
        **fastapi_kwargs: Any,
    ) -> Application:
        """Bootstrap the DI container, AOT-compile modules, and mount controllers onto FastAPI."""
        loader = ModuleLoader(strict_scopes=strict_scopes)
        modules = loader.load(root_module)
        root_ref = loader.get_module_ref(root_module)
        assert root_ref is not None

        container = DIContainer()
        user_lifespan = fastapi_kwargs.pop("lifespan", None)
        if "default_response_class" not in fastapi_kwargs and fast_json:
            fastapi_kwargs["default_response_class"] = _resolve_default_response_class(fast_json)

        @asynccontextmanager
        async def _lifespan(fapp: FastAPI) -> AsyncIterator[None]:
            set_default_app_container(container, root_ref)
            lifecycle_instances = await container.prewarm_singletons(modules)

            for inst in lifecycle_instances:
                if isinstance(inst, OnModuleInit):
                    res = inst.on_module_init()
                    if inspect.isawaitable(res):
                        await res

            for inst in lifecycle_instances:
                if isinstance(inst, OnApplicationBootstrap):
                    res = inst.on_application_bootstrap()
                    if inspect.isawaitable(res):
                        await res

            try:
                if user_lifespan is not None:
                    async with user_lifespan(fapp):
                        yield
                else:
                    yield
            finally:
                for inst in reversed(lifecycle_instances):
                    if isinstance(inst, OnModuleDestroy):
                        res = inst.on_module_destroy()
                        if inspect.isawaitable(res):
                            await res

                for inst in reversed(lifecycle_instances):
                    if isinstance(inst, BeforeApplicationShutdown):
                        res = inst.before_application_shutdown(None)
                        if inspect.isawaitable(res):
                            await res

                for inst in reversed(lifecycle_instances):
                    if isinstance(inst, OnApplicationShutdown):
                        res = inst.on_application_shutdown()
                        if inspect.isawaitable(res):
                            await res

        fastapi_app = FastAPI(title=title, version=version, lifespan=_lifespan, **fastapi_kwargs)

        app = Application(
            fastapi_app=fastapi_app,
            container=container,
            modules=modules,
            root_module_ref=root_ref,
            api_prefix=api_prefix,
            default_version=default_version,
        )

        async def _try_global_filters(request: Request, exc: Exception) -> Any | None:
            if not app._global_filters:
                return None
            req_cache = RequestContext.get_request_cache() or {}
            ctx = ExecutionContext(
                request=request,
                handler=lambda: None,
                controller_cls=root_ref.module_cls,
            )
            for filter_spec in app._global_filters:
                flt = await _resolve_component(filter_spec, container, root_ref, req_cache)
                caught_types = get_catch_metadata(type(flt))
                if isinstance(exc, caught_types):
                    return await _maybe_await(flt.catch(exc, ctx))
            return None

        @fastapi_app.exception_handler(HttpException)
        async def _http_exception_handler(request: Request, exc: HttpException) -> Any:
            filtered = await _try_global_filters(request, exc)
            if filtered is not None:
                return filtered
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
                headers=exc.headers,
            )

        @fastapi_app.exception_handler(RequestValidationError)
        async def _validation_exception_handler(
            request: Request, exc: RequestValidationError
        ) -> Any:
            filtered = await _try_global_filters(request, exc)
            if filtered is not None:
                return filtered
            return JSONResponse(
                status_code=422,
                content={
                    "statusCode": 422,
                    "message": "Validation Error",
                    "detail": exc.errors(),
                },
            )

        @fastapi_app.exception_handler(StarletteHTTPException)
        async def _starlette_http_exception_handler(
            request: Request, exc: StarletteHTTPException
        ) -> Any:
            filtered = await _try_global_filters(request, exc)
            if filtered is not None:
                return filtered
            return JSONResponse(
                status_code=exc.status_code,
                content={"statusCode": exc.status_code, "message": exc.detail},
                headers=getattr(exc, "headers", None),
            )

        # Mount compiled controllers, SSE routes, and WebSocket gateways
        app._mount_or_rebuild_routes()

        # Custom OpenAPI synthesizer merging guard-declared SecuritySchemes
        def _custom_openapi() -> dict[str, Any]:
            if fastapi_app.openapi_schema:
                return fastapi_app.openapi_schema
            schema = get_openapi(
                title=fastapi_app.title,
                version=fastapi_app.version,
                openapi_version=fastapi_app.openapi_version,
                summary=fastapi_app.summary,
                description=fastapi_app.description,
                routes=fastapi_app.routes,
                tags=fastapi_app.openapi_tags,
                servers=fastapi_app.servers,
            )
            if app._security_schemes:
                components = schema.setdefault("components", {})
                sec_schemes = components.setdefault("securitySchemes", {})
                for s_name, s_def in app._security_schemes.items():
                    sec_schemes.setdefault(s_name, s_def)
            fastapi_app.openapi_schema = schema
            return schema

        fastapi_app.openapi = _custom_openapi  # type: ignore[method-assign]

        # Compile pure-ASGI Radix-Trie Middleware Engine
        mw_rules = compile_middleware_rules(
            modules,
            api_prefix=api_prefix,
            default_version=default_version,
        )
        if mw_rules:
            fastapi_app.add_middleware(
                PureASGIMiddlewareEngine,
                container=container,
                rules=mw_rules,
                streaming_paths=app._streaming_paths,
            )

        # Outermost ASGI middleware: initializes & cleans up RequestContext per HTTP/WS request
        fastapi_app.add_middleware(
            RequestContextMiddleware,
            container=container,
            root_module_ref=root_ref,
        )

        return app


class NestAPI:
    """High-level NestAPI application supporting Django-inspired app registration."""

    def __init__(
        self,
        *,
        title: str = "NestAPI Application",
        version: str = "3.0.0",
        imports: Sequence[Any] = (),
        strict_scopes: bool = False,
        api_prefix: str = "",
        default_version: str | None = None,
        fast_json: bool = False,
        **fastapi_kwargs: Any,
    ) -> None:
        self._title = title
        self._version = version
        self._strict_scopes = strict_scopes
        self._api_prefix = api_prefix
        self._default_version = default_version
        self._fast_json = fast_json
        self._fastapi_kwargs = fastapi_kwargs
        self._shared_imports: list[Any] = list(imports)
        self._registered_apps: list[Any] = []
        self._registered_app_names: set[str] = set()
        self._middlewares: list[
            tuple[
                tuple[MiddlewareSpec, ...],
                tuple[str | type[Any], ...],
                tuple[str, ...],
                tuple[str, ...],
            ]
        ] = []
        self._global_guards: list[type[CanActivate] | CanActivate] = []
        self._global_interceptors: list[type[Interceptor] | Interceptor] = []
        self._global_filters: list[type[ExceptionFilter] | ExceptionFilter] = []
        self._global_pipes: list[type[PipeTransform] | PipeTransform] = []
        self._built_app: Application | None = None

    @property
    def registered_apps(self) -> tuple[Any, ...]:
        """Return the tuple of registered domain app classes."""
        return tuple(self._registered_apps)

    def register_shared_modules(self, *modules: Any) -> NestAPI:
        """Register shared/infrastructure modules (e.g. ConfigModule, PrismaModule)."""
        for mod in modules:
            if mod not in self._shared_imports:
                self._shared_imports.append(mod)
        self._built_app = None
        return self

    def register_app(self, app_cls: Any) -> NestAPI:
        """Register a single `@App`, `@Module`, or `DynamicModule` with duplicate protection."""
        if not isinstance(app_cls, DynamicModule) and get_module_metadata(app_cls) is None:
            cls_name = getattr(app_cls, "__name__", repr(app_cls))
            raise NestAPIException(
                f"Class '{cls_name}' must be decorated with @App() or @Module()."
            )
        if app_cls in self._registered_apps:
            cls_name = getattr(app_cls, "__name__", repr(app_cls))
            raise NestAPIException(
                f"Duplicate app registration: '{cls_name}' is already registered."
            )
        app_meta = get_app_metadata(app_cls)
        if app_meta is not None:
            if app_meta.name in self._registered_app_names:
                cls_name = getattr(app_cls, "__name__", repr(app_cls))
                raise NestAPIException(
                    f"Duplicate app name '{app_meta.name}' while registering '{cls_name}'."
                )
            self._registered_app_names.add(app_meta.name)

        self._registered_apps.append(app_cls)
        self._built_app = None
        return self

    def register_apps(self, apps: Sequence[Any]) -> NestAPI:
        """Register multiple `@App` or `@Module` domain classes."""
        for app_cls in apps:
            self.register_app(app_cls)
        return self

    def register_middleware(
        self,
        *middlewares: MiddlewareSpec,
        routes: Sequence[str | type[Any]] = ("*",),
        exclude: Sequence[str] = (),
        methods: Sequence[str] = (),
    ) -> NestAPI:
        """Register class-based or pure-ASGI middleware for the specified routes or controllers."""
        self._middlewares.append(
            (
                middlewares,
                tuple(routes),
                tuple(exclude),
                tuple(str(m).upper() for m in methods),
            )
        )
        self._built_app = None
        return self

    def use_global_guards(self, *guards: type[CanActivate] | CanActivate) -> NestAPI:
        """Register guards applied to every route in the application."""
        self._global_guards.extend(guards)
        if self._built_app is not None:
            self._built_app.use_global_guards(*guards)
        return self

    def use_global_interceptors(self, *interceptors: type[Interceptor] | Interceptor) -> NestAPI:
        """Register interceptors applied to every route in the application."""
        self._global_interceptors.extend(interceptors)
        if self._built_app is not None:
            self._built_app.use_global_interceptors(*interceptors)
        return self

    def use_global_filters(self, *filters: type[ExceptionFilter] | ExceptionFilter) -> NestAPI:
        """Register exception filters applied to every route in the application."""
        self._global_filters.extend(filters)
        if self._built_app is not None:
            self._built_app.use_global_filters(*filters)
        return self

    def use_global_pipes(self, *pipes: type[PipeTransform] | PipeTransform) -> NestAPI:
        """Register pipes applied to every route in the application."""
        self._global_pipes.extend(pipes)
        if self._built_app is not None:
            self._built_app.use_global_pipes(*pipes)
        return self

    def build(self) -> Application:
        """Build (or return the cached) `Application` from registered apps and shared modules."""
        if self._built_app is not None:
            return self._built_app

        all_imports = [*self._shared_imports, *self._registered_apps]
        mw_specs = list(self._middlewares)

        @Module(imports=all_imports)
        class _NestAPIRootModule:
            def configure(self, consumer: MiddlewareConsumer) -> None:
                for middlewares, routes, excluded, methods in mw_specs:
                    builder = consumer.apply(*middlewares)
                    if excluded:
                        builder.exclude(*excluded)
                    builder.for_routes(*routes, methods=methods)

        app = AppFactory.create(
            _NestAPIRootModule,
            title=self._title,
            version=self._version,
            strict_scopes=self._strict_scopes,
            api_prefix=self._api_prefix,
            default_version=self._default_version,
            fast_json=self._fast_json,
            **dict(self._fastapi_kwargs),
        )
        if (
            self._global_guards
            or self._global_interceptors
            or self._global_filters
            or self._global_pipes
        ):
            app._global_guards.extend(self._global_guards)
            app._global_interceptors.extend(self._global_interceptors)
            app._global_filters.extend(self._global_filters)
            app._global_pipes.extend(self._global_pipes)
            app._mount_or_rebuild_routes()

        self._built_app = app
        return app

    def get_fastapi_instance(self) -> FastAPI:
        """Return the underlying `FastAPI` instance."""
        return self.build().get_fastapi_instance()

    @property
    def fastapi_app(self) -> FastAPI:
        """Return the underlying `FastAPI` instance."""
        return self.get_fastapi_instance()

    def resolve(self, token: Any, module_cls: Any | None = None) -> Any:
        """Synchronously resolve a provider token from the DI container."""
        return self.build().resolve(token, module_cls=module_cls)

    async def aresolve(self, token: Any, module_cls: Any | None = None) -> Any:
        """Asynchronously resolve a provider token from the DI container."""
        return await self.build().aresolve(token, module_cls=module_cls)

    def run(
        self,
        host: str = "127.0.0.1",
        port: int = 8000,
        **uvicorn_kwargs: Any,
    ) -> None:
        """Start the Uvicorn ASGI server."""
        self.build().run(host=host, port=port, **uvicorn_kwargs)


def discover_apps(package_name: str = "apps") -> list[type[Any]]:
    """Discover `@App`-decorated classes from `<package_name>.<app>.app` submodules."""
    pkg = importlib.import_module(package_name)
    pkg_path = getattr(pkg, "__path__", None)
    if pkg_path is None:
        return []

    discovered: list[type[Any]] = []
    seen: set[type[Any]] = set()
    for module_info in sorted(pkgutil.iter_modules(pkg_path), key=lambda m: m.name):
        if not module_info.ispkg:
            continue
        app_mod_name = f"{package_name}.{module_info.name}.app"
        try:
            app_mod = importlib.import_module(app_mod_name)
        except ModuleNotFoundError:
            continue
        for attr_name in dir(app_mod):
            obj = getattr(app_mod, attr_name)
            if isinstance(obj, type) and is_app(obj) and obj not in seen:
                seen.add(obj)
                discovered.append(obj)
    return discovered
