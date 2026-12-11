from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, TypeVar, overload

from fastapi import FastAPI

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.interfaces import (
    ClassProvider,
    FactoryProvider,
    Provider,
    ValueProvider,
)
from nestapi_framework.core.application import AppFactory, Application
from nestapi_framework.decorators.module import Global, Module

T = TypeVar("T")


class TestingModule:
    """Compiled isolated NestAPI module for fast unit and integration tests."""

    def __init__(self, application: Application) -> None:
        self._app = application

    @property
    def application(self) -> Application:
        return self._app

    @property
    def fastapi_app(self) -> FastAPI:
        return self._app.get_fastapi_instance()

    @overload
    def get(self, token: type[T], *, module_cls: Any | None = None) -> T: ...

    @overload
    def get(self, token: Any, *, module_cls: Any | None = None) -> Any: ...

    def get(self, token: Any, *, module_cls: Any | None = None) -> Any:
        """Synchronously resolve a provider from the compiled testing module."""
        return self._app.resolve(token, module_cls=module_cls)

    async def aget(self, token: Any, *, module_cls: Any | None = None) -> Any:
        """Asynchronously resolve a provider (supports async `FactoryProvider`s)."""
        return await self._app.aresolve(token, module_cls=module_cls)

    def create_client(self) -> TestClient:
        """Return a `fastapi.testclient.TestClient` bound to this testing module."""
        from fastapi.testclient import TestClient

        return TestClient(self._app.get_fastapi_instance())


class ProviderOverrideBuilder:
    """Fluent override builder returned by `TestingModuleBuilder.override_provider(token)`."""

    def __init__(self, parent: TestingModuleBuilder, token: Any) -> None:
        self._parent = parent
        self._token = token

    def use_value(self, value: Any) -> TestingModuleBuilder:
        self._parent._overrides[self._token] = ValueProvider(provide=self._token, use_value=value)
        return self._parent

    def use_class(self, cls: type[Any], *, scope: Scope | None = None) -> TestingModuleBuilder:
        self._parent._overrides[self._token] = ClassProvider(
            provide=self._token, use_class=cls, scope=scope
        )
        return self._parent

    def use_factory(
        self,
        factory: Callable[..., Any],
        *,
        inject: Sequence[Any] = (),
        scope: Scope = Scope.SINGLETON,
    ) -> TestingModuleBuilder:
        self._parent._overrides[self._token] = FactoryProvider(
            provide=self._token, use_factory=factory, inject=inject, scope=scope
        )
        return self._parent


class TestingModuleBuilder:
    """NestJS-inspired fluent test harness supporting provider & guard overrides."""

    def __init__(
        self,
        *,
        imports: Sequence[Any] = (),
        controllers: Sequence[type[Any]] = (),
        providers: Sequence[Provider] = (),
        exports: Sequence[Any] = (),
        gateways: Sequence[type[Any]] = (),
    ) -> None:
        self._imports = list(imports)
        self._controllers = list(controllers)
        self._providers = list(providers)
        self._exports = list(exports)
        self._gateways = list(gateways)
        self._overrides: dict[Any, Provider] = {}

    def override_provider(self, token: Any) -> ProviderOverrideBuilder:
        """Override any provider token across all loaded modules in this test app."""
        return ProviderOverrideBuilder(self, token)

    def override_guard(self, guard_cls: type[Any]) -> ProviderOverrideBuilder:
        """Override a guard class across all loaded modules in this test app."""
        return ProviderOverrideBuilder(self, guard_cls)

    def compile_sync(self, **app_kwargs: Any) -> TestingModule:
        """Synchronously compile the testing module and apply all provider/guard overrides."""
        overrides = dict(self._overrides)
        imports = list(self._imports)

        if overrides:
            override_providers = list(overrides.values())
            override_tokens = list(overrides.keys())

            @Global()
            @Module(providers=override_providers, exports=override_tokens)
            class _TestOverridesModule:
                pass

            imports.append(_TestOverridesModule)

        @Module(
            imports=imports,
            controllers=self._controllers,
            providers=self._providers,
            exports=self._exports,
            gateways=self._gateways,
        )
        class _TestingRootModule:
            pass

        app = AppFactory.create(_TestingRootModule, **app_kwargs)

        # Force overrides to take precedence over every loaded module's own/imported bindings
        if overrides:
            override_ref = next(
                (m for m in app.modules if m.module_cls.__name__ == "_TestOverridesModule"),
                None,
            )
            if override_ref is not None:
                for mod_ref in app.modules:
                    if mod_ref is override_ref:
                        continue
                    for tok, binding in override_ref.own_providers.items():
                        if tok in mod_ref.visible_providers or tok in mod_ref.own_providers:
                            mod_ref.visible_providers[tok] = binding
                        if tok in mod_ref.own_providers:
                            mod_ref.own_providers[tok] = binding
                        mod_ref.compiled_plans.clear()
                app._mount_or_rebuild_routes()

        return TestingModule(app)

    async def compile(self, **app_kwargs: Any) -> TestingModule:
        """Compile the testing module asynchronously (compatible with `await Test...compile()`)."""
        return self.compile_sync(**app_kwargs)


class Test:
    """Entry point for NestJS-style isolated module testing (`Test.create_testing_module`)."""

    @staticmethod
    def create_testing_module(
        *,
        imports: Sequence[Any] = (),
        controllers: Sequence[type[Any]] = (),
        providers: Sequence[Provider] = (),
        exports: Sequence[Any] = (),
        gateways: Sequence[type[Any]] = (),
    ) -> TestingModuleBuilder:
        return TestingModuleBuilder(
            imports=imports,
            controllers=controllers,
            providers=providers,
            exports=exports,
            gateways=gateways,
        )
