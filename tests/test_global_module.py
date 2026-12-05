"""Tests for @Global() module support in nestapi-framework.

Covers:
- @Global() applied before or after @Module() (both stacking orders)
- Global exports visible in sibling/child modules without explicit import
- Private providers in @Global() modules still raise ProviderNotFoundException
- Local own-provider and explicit-import precedence over global exports
- PrismaModule.for_root() with is_global=True (default) and is_global=False
- Duplicate @Global() token conflict raises NestAPIException
- Non-global modules retain strict encapsulation as before
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import pytest

from nestapi_framework import (
    AppFactory,
    ClassProvider,
    Controller,
    Get,
    Global,
    Injectable,
    Module,
    NestAPIException,
    PrismaModule,
    PrismaService,
    ProviderNotFoundException,
    Scope,
    is_global_module,
)

# ---------------------------------------------------------------------------
# Shared fakes
# ---------------------------------------------------------------------------


@Injectable(scope=Scope.SINGLETON)
class GlobalSvc:
    def tag(self) -> str:
        return "from-global"


@Injectable(scope=Scope.SINGLETON)
class GlobalPrivateSvc:
    """Intentionally NOT exported — must stay private to its module."""


# ---------------------------------------------------------------------------
# 1. is_global_module helper
# ---------------------------------------------------------------------------


def test_is_global_module_true_when_global_applied() -> None:
    @Global()
    @Module()
    class AModule:
        pass

    assert is_global_module(AModule) is True


def test_is_global_module_false_without_global() -> None:
    @Module()
    class BModule:
        pass

    assert is_global_module(BModule) is False


# ---------------------------------------------------------------------------
# 2. Both stacking orders produce the same result
# ---------------------------------------------------------------------------


def test_global_before_module_decorator_order() -> None:
    """@Global() applied outermost (runs last), @Module() innermost."""

    @Global()
    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    class OuterGlobalFirst:
        pass

    assert is_global_module(OuterGlobalFirst) is True


def test_global_after_module_decorator_order() -> None:
    """@Module() applied outermost (runs last), @Global() innermost."""

    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    @Global()
    class OuterModuleFirst:
        pass

    assert is_global_module(OuterModuleFirst) is True


# ---------------------------------------------------------------------------
# 3. Global exports visible without explicit import
# ---------------------------------------------------------------------------


def test_global_export_visible_in_sibling_module_without_import() -> None:
    """UsersModule and OrdersModule never import CoreGlobalModule, but both
    should resolve GlobalSvc because CoreGlobalModule is @Global()."""

    @Global()
    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    class CoreGlobalModule:
        pass

    @Injectable()
    class UserService:
        def __init__(self, svc: GlobalSvc) -> None:
            self.svc = svc

    @Injectable()
    class OrderService:
        def __init__(self, svc: GlobalSvc) -> None:
            self.svc = svc

    @Module(providers=[UserService])
    class UsersModule:
        pass

    @Module(providers=[OrderService])
    class OrdersModule:
        pass

    @Module(imports=[CoreGlobalModule, UsersModule, OrdersModule])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)

    user_svc = app.resolve(UserService, module_cls=UsersModule)
    order_svc = app.resolve(OrderService, module_cls=OrdersModule)

    assert user_svc.svc.tag() == "from-global"
    assert order_svc.svc.tag() == "from-global"


def test_global_singleton_shared_across_all_modules() -> None:
    """All modules receive the identical GlobalSvc singleton instance."""

    @Global()
    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    class SharedGlobalModule:
        pass

    @Injectable()
    class ConsumerA:
        def __init__(self, svc: GlobalSvc) -> None:
            self.svc = svc

    @Injectable()
    class ConsumerB:
        def __init__(self, svc: GlobalSvc) -> None:
            self.svc = svc

    @Module(providers=[ConsumerA])
    class ModA:
        pass

    @Module(providers=[ConsumerB])
    class ModB:
        pass

    @Module(imports=[SharedGlobalModule, ModA, ModB])
    class RootModule:
        pass

    app = AppFactory.create(RootModule)
    ca = app.resolve(ConsumerA, module_cls=ModA)
    cb = app.resolve(ConsumerB, module_cls=ModB)

    assert ca.svc is cb.svc, "Global singleton must be the same instance across all modules"


# ---------------------------------------------------------------------------
# 4. Private providers in @Global() module must NOT leak
# ---------------------------------------------------------------------------


def test_private_provider_in_global_module_raises_provider_not_found() -> None:
    """GlobalPrivateSvc is registered but NOT in exports — must remain private."""

    @Global()
    @Module(providers=[GlobalSvc, GlobalPrivateSvc], exports=[GlobalSvc])
    class LimitedGlobalModule:
        pass

    @Injectable()
    class ConsumerService:
        def __init__(self, priv: GlobalPrivateSvc) -> None:
            self.priv = priv

    @Module(providers=[ConsumerService])
    class FeatureModule:
        pass

    @Module(imports=[LimitedGlobalModule, FeatureModule])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)

    with pytest.raises(ProviderNotFoundException):
        app.resolve(ConsumerService, module_cls=FeatureModule)


# ---------------------------------------------------------------------------
# 5. Precedence: own provider wins over global
# ---------------------------------------------------------------------------


def test_own_provider_overrides_global_export() -> None:
    """When a module registers its own binding for the same token as a @Global()
    module, the local binding must win."""

    @Injectable(scope=Scope.SINGLETON)
    class LocalOverrideSvc(GlobalSvc):
        def tag(self) -> str:
            return "local-override"

    @Global()
    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    class GlobalCore:
        pass

    @Module(
        providers=[ClassProvider(provide=GlobalSvc, use_class=LocalOverrideSvc)],
    )
    class LocalModule:
        pass

    @Module(imports=[GlobalCore, LocalModule])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)
    resolved = app.resolve(GlobalSvc, module_cls=LocalModule)
    assert resolved.tag() == "local-override"


def test_explicit_import_overrides_global_export() -> None:
    """An explicitly imported export must shadow a @Global() export with the same token."""

    @Injectable(scope=Scope.SINGLETON)
    class AltGlobalSvc(GlobalSvc):
        def tag(self) -> str:
            return "from-explicit-import"

    @Global()
    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    class GlobalMod:
        pass

    @Module(
        providers=[ClassProvider(provide=GlobalSvc, use_class=AltGlobalSvc)],
        exports=[GlobalSvc],
    )
    class ExplicitMod:
        pass

    @Injectable()
    class Consumer:
        def __init__(self, svc: GlobalSvc) -> None:
            self.svc = svc

    @Module(imports=[ExplicitMod], providers=[Consumer])
    class FeatureMod:
        pass

    @Module(imports=[GlobalMod, FeatureMod])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)
    consumer = app.resolve(Consumer, module_cls=FeatureMod)
    assert consumer.svc.tag() == "from-explicit-import"


# ---------------------------------------------------------------------------
# 6. Duplicate @Global() token conflict
# ---------------------------------------------------------------------------


def test_duplicate_global_token_raises_nestapi_exception() -> None:
    """Two @Global() modules exporting the same token must raise NestAPIException."""

    @Injectable(scope=Scope.SINGLETON)
    class DupSvc:
        def tag(self) -> str:
            return "first"

    @Injectable(scope=Scope.SINGLETON)
    class DupSvc2(DupSvc):
        def tag(self) -> str:
            return "second"

    @Global()
    @Module(
        providers=[ClassProvider(provide=DupSvc, use_class=DupSvc)],
        exports=[DupSvc],
    )
    class GlobalAlpha:
        pass

    @Global()
    @Module(
        providers=[ClassProvider(provide=DupSvc, use_class=DupSvc2)],
        exports=[DupSvc],
    )
    class GlobalBeta:
        pass

    @Module(imports=[GlobalAlpha, GlobalBeta])
    class AppModule:
        pass

    with pytest.raises(NestAPIException, match="Global module conflict"):
        AppFactory.create(AppModule)


# ---------------------------------------------------------------------------
# 7. Non-global modules keep strict encapsulation
# ---------------------------------------------------------------------------


def test_non_global_module_still_enforces_encapsulation() -> None:
    """Adding @Global() to other modules must not accidentally break strict
    encapsulation for non-global modules."""

    @Injectable()
    class SecretSvc:
        pass

    @Module(providers=[SecretSvc])  # no exports, not global
    class StrictModule:
        pass

    @Injectable()
    class AttemptingConsumer:
        def __init__(self, s: SecretSvc) -> None:
            self.s = s

    @Module(imports=[StrictModule], providers=[AttemptingConsumer])
    class FeatureModule:
        pass

    @Module(imports=[FeatureModule])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)
    with pytest.raises(ProviderNotFoundException):
        app.resolve(AttemptingConsumer, module_cls=FeatureModule)


# ---------------------------------------------------------------------------
# 8. PrismaModule.for_root() global behaviour
# ---------------------------------------------------------------------------


class _FakePrismaClient:
    """Minimal Prisma-shaped fake for lifecycle testing."""

    def __init__(self) -> None:
        self.connected = False
        self.disconnected = False

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.disconnected = True

    @asynccontextmanager  # type: ignore[arg-type]
    async def tx(self) -> Any:
        yield self


def test_prisma_for_root_is_global_by_default() -> None:
    """PrismaModule.for_root() with default is_global=True must mark the
    dynamic module as global."""
    mod = PrismaModule.for_root(client_factory=lambda: _FakePrismaClient())
    assert is_global_module(mod) is True


def test_prisma_for_root_is_global_false_opts_out() -> None:
    """PrismaModule.for_root(is_global=False) must NOT mark the module global."""
    mod = PrismaModule.for_root(client_factory=lambda: _FakePrismaClient(), is_global=False)
    assert is_global_module(mod) is False


def test_prisma_for_root_global_resolves_in_feature_module_without_import() -> None:
    """With is_global=True, UsersModule and OrdersModule can inject PrismaService
    without having PrismaModule in their own imports list."""
    fake = _FakePrismaClient()

    @Injectable()
    class UserRepository:
        def __init__(self, prisma: PrismaService) -> None:
            self.prisma = prisma

    @Injectable()
    class OrderRepository:
        def __init__(self, prisma: PrismaService) -> None:
            self.prisma = prisma

    @Module(providers=[UserRepository])  # no PrismaModule import here
    class UsersModule:
        pass

    @Module(providers=[OrderRepository])  # no PrismaModule import here
    class OrdersModule:
        pass

    @Module(
        imports=[
            PrismaModule.for_root(client_factory=lambda: fake, is_global=True),
            UsersModule,
            OrdersModule,
        ]
    )
    class AppModule:
        pass

    app = AppFactory.create(AppModule)

    user_repo = app.resolve(UserRepository, module_cls=UsersModule)
    order_repo = app.resolve(OrderRepository, module_cls=OrdersModule)

    assert isinstance(user_repo.prisma, PrismaService)
    assert isinstance(order_repo.prisma, PrismaService)
    # Both receive the same singleton
    assert user_repo.prisma is order_repo.prisma


def test_prisma_for_root_non_global_raises_without_import() -> None:
    """With is_global=False, feature modules must explicitly import PrismaModule or
    PrismaService will not be resolvable."""
    fake = _FakePrismaClient()

    @Injectable()
    class UserRepository:
        def __init__(self, prisma: PrismaService) -> None:
            self.prisma = prisma

    @Module(providers=[UserRepository])  # no PrismaModule import
    class UsersModule:
        pass

    @Module(
        imports=[
            PrismaModule.for_root(client_factory=lambda: fake, is_global=False),
            UsersModule,
        ]
    )
    class AppModule:
        pass

    app = AppFactory.create(AppModule)

    with pytest.raises(ProviderNotFoundException):
        app.resolve(UserRepository, module_cls=UsersModule)


# ---------------------------------------------------------------------------
# 9. HTTP round-trip: @Global() service injectable through request pipeline
# ---------------------------------------------------------------------------


def test_global_service_injectable_in_http_controller() -> None:
    """@Global() provider resolves correctly during a live HTTP request."""
    from fastapi.testclient import TestClient

    @Global()
    @Module(providers=[GlobalSvc], exports=[GlobalSvc])
    class HttpGlobalModule:
        pass

    @Controller("/global-test", tags=["GlobalTest"])
    class GlobalTestController:
        def __init__(self, svc: GlobalSvc) -> None:
            self._svc = svc

        @Get("/")
        async def ping(self) -> dict[str, str]:
            return {"tag": self._svc.tag()}

    @Module(controllers=[GlobalTestController])
    class ApiModule:
        pass

    @Module(imports=[HttpGlobalModule, ApiModule])
    class AppRoot:
        pass

    app = AppFactory.create(AppRoot)
    client = TestClient(app.get_fastapi_instance())
    resp = client.get("/global-test/")
    assert resp.status_code == 200
    assert resp.json() == {"tag": "from-global"}
