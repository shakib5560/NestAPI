from __future__ import annotations

import importlib
import pkgutil
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import HttpException, NestAPIException
from nestapi_framework.common.interfaces import (
    CanActivate,
    ExceptionFilter,
    Interceptor,
    MiddlewareConfig,
    MiddlewareConsumer,
    NestMiddleware,
    PipeTransform,
)
from nestapi_framework.common.lifecycle import (
    BeforeApplicationShutdown,
    OnApplicationBootstrap,
    OnApplicationShutdown,
    OnModuleDestroy,
    OnModuleInit,
)
from nestapi_framework.concurrency.context import RequestContextMiddleware
from nestapi_framework.core.container import DIContainer
from nestapi_framework.core.module_loader import ModuleLoader, ModuleRef
from nestapi_framework.core.router_adapter import RouterAdapter, _maybe_await, _resolve_component
from nestapi_framework.decorators.app import get_app_metadata, is_app
from nestapi_framework.decorators.controller import get_controller_metadata
from nestapi_framework.decorators.module import Module, get_module_metadata


def _resolve_route_prefixes(routes: list[str | type[Any]]) -> list[str]:
    if not routes:
        return ["/"]
    prefixes: list[str] = []
    for route in routes:
        if isinstance(route, str):
            if route == "*":
                prefixes.append("/")
            else:
                prefixes.append("/" + route.lstrip("/") if route else "/")
        elif isinstance(route, type):
            meta = get_controller_metadata(route)
            if meta is not None:
                prefixes.append(meta.prefix or "/")
    return prefixes or ["/"]


def _path_matches(path: str, prefixes: list[str]) -> bool:
    for prefix in prefixes:
        if prefix == "/" or path == prefix or path.startswith(prefix.rstrip("/") + "/"):
            return True
    return False


class Application:
    """Wrapper around a FastAPI application managed by NestAPI's IoC container."""

    def __init__(
        self,
        fastapi_app: FastAPI,
        container: DIContainer,
        modules: list[ModuleRef],
        root_module_ref: ModuleRef,
    ) -> None:
        self._fastapi_app = fastapi_app
        self._container = container
        self._modules = modules
        self._root_module_ref = root_module_ref
        self._global_guards: list[type[CanActivate] | CanActivate] = []
        self._global_interceptors: list[type[Interceptor] | Interceptor] = []
        self._global_filters: list[type[ExceptionFilter] | ExceptionFilter] = []
        self._global_pipes: list[type[PipeTransform] | PipeTransform] = []

    def get_fastapi_instance(self) -> FastAPI:
        """Return the underlying `FastAPI` instance as an escape hatch."""
        return self._fastapi_app

    def use_global_guards(self, *guards: type[CanActivate] | CanActivate) -> Application:
        """Register guards applied to every route in the application."""
        self._global_guards.extend(guards)
        return self

    def use_global_interceptors(
        self, *interceptors: type[Interceptor] | Interceptor
    ) -> Application:
        """Register interceptors applied to every route in the application."""
        self._global_interceptors.extend(interceptors)
        return self

    def use_global_filters(self, *filters: type[ExceptionFilter] | ExceptionFilter) -> Application:
        """Register exception filters applied to every route in the application."""
        self._global_filters.extend(filters)
        return self

    def use_global_pipes(self, *pipes: type[PipeTransform] | PipeTransform) -> Application:
        """Register pipes applied to every route in the application."""
        self._global_pipes.extend(pipes)
        return self

    def resolve(self, token: Any, module_cls: type[Any] | None = None) -> Any:
        """Resolve a provider token from the root module (or a specified module)."""
        target_ref = self._root_module_ref
        if module_cls is not None:
            for mod in self._modules:
                if mod.module_cls is module_cls:
                    target_ref = mod
                    break
        return self._container.resolve(token, target_ref)

    def run(
        self,
        host: str = "127.0.0.1",
        port: int = 8000,
        **uvicorn_kwargs: Any,
    ) -> None:
        """Start the Uvicorn ASGI server."""
        uvicorn.run(self._fastapi_app, host=host, port=port, **uvicorn_kwargs)


class AppFactory:
    """Factory responsible for booting the NestAPI module graph and FastAPI app."""

    @staticmethod
    def create(
        root_module: type[Any],
        *,
        title: str = "NestAPI Application",
        version: str = "0.1.0",
        **fastapi_kwargs: Any,
    ) -> Application:
        """Bootstrap the DI container, load all modules, and mount controllers onto FastAPI."""
        loader = ModuleLoader()
        modules = loader.load(root_module)
        root_ref = loader.get_module_ref(root_module)
        assert root_ref is not None

        container = DIContainer()
        user_lifespan = fastapi_kwargs.pop("lifespan", None)

        @asynccontextmanager
        async def _lifespan(fapp: FastAPI) -> AsyncIterator[None]:
            lifecycle_instances: list[Any] = []
            for mod_ref in modules:
                if mod_ref.instance is not None:
                    lifecycle_instances.append(mod_ref.instance)
                for token, binding in mod_ref.own_providers.items():
                    if binding.scope == Scope.SINGLETON:
                        lifecycle_instances.append(container.resolve(token, mod_ref))

            for inst in lifecycle_instances:
                if isinstance(inst, OnModuleInit):
                    await inst.on_module_init()

            for inst in lifecycle_instances:
                if isinstance(inst, OnApplicationBootstrap):
                    await inst.on_application_bootstrap()

            try:
                if user_lifespan is not None:
                    async with user_lifespan(fapp):
                        yield
                else:
                    yield
            finally:
                for inst in reversed(lifecycle_instances):
                    if isinstance(inst, OnModuleDestroy):
                        await inst.on_module_destroy()

                for inst in reversed(lifecycle_instances):
                    if isinstance(inst, BeforeApplicationShutdown):
                        await inst.before_application_shutdown(None)

                for inst in reversed(lifecycle_instances):
                    if isinstance(inst, OnApplicationShutdown):
                        await inst.on_application_shutdown()

        fastapi_app = FastAPI(title=title, version=version, lifespan=_lifespan, **fastapi_kwargs)

        @fastapi_app.exception_handler(HttpException)
        async def _http_exception_handler(_request: Request, exc: HttpException) -> JSONResponse:
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
                headers=exc.headers,
            )

        app = Application(
            fastapi_app=fastapi_app,
            container=container,
            modules=modules,
            root_module_ref=root_ref,
        )

        adapter = RouterAdapter(
            container=container,
            global_guards=app._global_guards,
            global_interceptors=app._global_interceptors,
            global_filters=app._global_filters,
            global_pipes=app._global_pipes,
        )

        # Register controllers from all loaded modules
        for mod_ref in modules:
            for ctrl_cls in mod_ref.metadata.controllers:
                router = adapter.build_router(ctrl_cls, mod_ref)
                fastapi_app.include_router(router)

        # Register class-based middlewares configured on modules
        for mod_ref in modules:
            for mw_config in mod_ref.middleware_consumer.configs:
                AppFactory._register_middleware(fastapi_app, container, mod_ref, mw_config)

        # Outermost ASGI middleware: initializes & cleans up RequestContext per request
        fastapi_app.add_middleware(RequestContextMiddleware)

        return app

    @staticmethod
    def _register_middleware(
        fastapi_app: FastAPI,
        container: DIContainer,
        mod_ref: ModuleRef,
        config: MiddlewareConfig,
    ) -> None:
        prefixes = _resolve_route_prefixes(config.routes)

        for mw_spec in reversed(config.middlewares):

            async def dispatch(
                request: Request,
                call_next: Callable[[Request], Awaitable[Response]],
                spec: type[NestMiddleware] | NestMiddleware = mw_spec,
                route_prefixes: list[str] = prefixes,
            ) -> Response:
                if not _path_matches(request.url.path, route_prefixes):
                    return await call_next(request)
                mw_instance: NestMiddleware = _resolve_component(
                    spec, container, mod_ref, request_cache={}
                )
                response: Response = await _maybe_await(mw_instance.use(request, call_next))
                return response

            fastapi_app.add_middleware(BaseHTTPMiddleware, dispatch=dispatch)


class NestAPI:
    """High-level NestAPI application supporting Django-inspired app registration.

    Example::

        from nestapi_framework import NestAPI
        from apps.users.app import UsersApp
        from apps.products.app import ProductsApp

        app = NestAPI(title="My API")
        app.register_apps([UsersApp, ProductsApp])
        fastapi_app = app.get_fastapi_instance()
    """

    def __init__(
        self,
        *,
        title: str = "NestAPI Application",
        version: str = "0.1.0",
        imports: Sequence[type[Any]] = (),
        **fastapi_kwargs: Any,
    ) -> None:
        self._title = title
        self._version = version
        self._fastapi_kwargs = fastapi_kwargs
        self._shared_imports: list[type[Any]] = list(imports)
        self._registered_apps: list[type[Any]] = []
        self._registered_app_names: set[str] = set()
        self._middlewares: list[
            tuple[
                tuple[type[NestMiddleware] | NestMiddleware, ...],
                tuple[str | type[Any], ...],
            ]
        ] = []
        self._global_guards: list[type[CanActivate] | CanActivate] = []
        self._global_interceptors: list[type[Interceptor] | Interceptor] = []
        self._global_filters: list[type[ExceptionFilter] | ExceptionFilter] = []
        self._global_pipes: list[type[PipeTransform] | PipeTransform] = []
        self._built_app: Application | None = None

    @property
    def registered_apps(self) -> tuple[type[Any], ...]:
        """Return the tuple of registered domain app classes."""
        return tuple(self._registered_apps)

    def register_shared_modules(self, *modules: type[Any]) -> NestAPI:
        """Register shared/infrastructure modules (e.g. ConfigModule, PrismaModule)."""
        for mod in modules:
            if mod not in self._shared_imports:
                self._shared_imports.append(mod)
        self._built_app = None
        return self

    def register_app(self, app_cls: type[Any]) -> NestAPI:
        """Register a single `@App` or `@Module` domain class with duplicate protection."""
        if get_module_metadata(app_cls) is None:
            raise NestAPIException(
                f"Class '{app_cls.__name__}' must be decorated with @App() or @Module()."
            )
        if app_cls in self._registered_apps:
            raise NestAPIException(
                f"Duplicate app registration: '{app_cls.__name__}' is already registered."
            )
        app_meta = get_app_metadata(app_cls)
        if app_meta is not None:
            if app_meta.name in self._registered_app_names:
                raise NestAPIException(
                    f"Duplicate app name '{app_meta.name}' while registering '{app_cls.__name__}'."
                )
            self._registered_app_names.add(app_meta.name)

        self._registered_apps.append(app_cls)
        self._built_app = None
        return self

    def register_apps(self, apps: Sequence[type[Any]]) -> NestAPI:
        """Register multiple `@App` or `@Module` domain classes."""
        for app_cls in apps:
            self.register_app(app_cls)
        return self

    def register_middleware(
        self,
        *middlewares: type[NestMiddleware] | NestMiddleware,
        routes: Sequence[str | type[Any]] = ("*",),
    ) -> NestAPI:
        """Register class-based middleware for the specified routes or controllers."""
        self._middlewares.append((middlewares, tuple(routes)))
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
                for middlewares, routes in mw_specs:
                    consumer.apply(*middlewares).for_routes(*routes)

        app = AppFactory.create(
            _NestAPIRootModule,
            title=self._title,
            version=self._version,
            **dict(self._fastapi_kwargs),
        )
        if self._global_guards:
            app.use_global_guards(*self._global_guards)
        if self._global_interceptors:
            app.use_global_interceptors(*self._global_interceptors)
        if self._global_filters:
            app.use_global_filters(*self._global_filters)
        if self._global_pipes:
            app.use_global_pipes(*self._global_pipes)

        self._built_app = app
        return app

    def get_fastapi_instance(self) -> FastAPI:
        """Return the underlying `FastAPI` instance."""
        return self.build().get_fastapi_instance()

    @property
    def fastapi_app(self) -> FastAPI:
        """Return the underlying `FastAPI` instance."""
        return self.get_fastapi_instance()

    def resolve(self, token: Any, module_cls: type[Any] | None = None) -> Any:
        """Resolve a provider token from the DI container."""
        return self.build().resolve(token, module_cls=module_cls)

    def run(
        self,
        host: str = "127.0.0.1",
        port: int = 8000,
        **uvicorn_kwargs: Any,
    ) -> None:
        """Start the Uvicorn ASGI server."""
        self.build().run(host=host, port=port, **uvicorn_kwargs)


def discover_apps(package_name: str = "apps") -> list[type[Any]]:
    """Discover `@App`-decorated classes from `<package_name>.<app>.app` submodules.

    Each submodule `<package_name>.<subpkg>.app` is imported in sorted order and any
    class decorated with `@App(...)` is returned.
    """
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
