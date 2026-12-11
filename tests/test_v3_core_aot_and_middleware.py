"""Tests for NestAPI v3.0 Milestone 1: AOT DI Compiler, Scope Coloring, & Pure-ASGI Middleware."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from unittest.mock import patch

import pytest
from fastapi import Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.types import ASGIApp, Message, Receive, Send
from starlette.types import Scope as ASGIScope

from nestapi_framework import (
    App,
    AppFactory,
    ArgumentMetadata,
    CanActivate,
    Catch,
    Controller,
    ExceptionFilter,
    ExecutionContext,
    Get,
    HttpMethod,
    Injectable,
    MiddlewareConsumer,
    Module,
    NestAPI,
    NestMiddleware,
    NestModule,
    PipeTransform,
    Post,
    Scope,
    UseGuards,
    UsePipes,
    ValueProvider,
)
from nestapi_framework.common import (
    DynamicModule,
    ExistingProvider,
    FactoryProvider,
    Inject,
    InjectAll,
    PureASGIMiddleware,
    ScopeViolationException,
)


def test_aot_singleton_controller_cached_and_zero_hotpath_reflection() -> None:
    """Singleton-safe controllers instantiate once and perform zero inspect.signature at runtime."""
    init_calls = 0

    @Injectable()
    class FastService:
        def greet(self) -> str:
            return "blazing"

    @Controller("/fast")
    class FastController:
        def __init__(self, svc: FastService) -> None:
            nonlocal init_calls
            init_calls += 1
            self._svc = svc

        @Get("/ping")
        async def ping(self) -> dict[str, str]:
            return {"msg": self._svc.greet()}

    @Module(controllers=[FastController], providers=[FastService])
    class FastModule:
        pass

    app = AppFactory.create(FastModule)
    with TestClient(app.get_fastapi_instance()) as client:
        assert init_calls == 1  # Pre-instantiated at lifespan boot

        from nestapi_framework.core import compiler as compiler_mod

        real_compile = compiler_mod.compile_injection_plan
        with patch.object(compiler_mod, "compile_injection_plan", wraps=real_compile) as spy:
            for _ in range(5):
                resp = client.get("/fast/ping")
                assert resp.status_code == 200
                assert resp.json() == {"msg": "blazing"}
            assert spy.call_count == 0

        assert init_calls == 1


def test_captive_dependency_auto_bubbles_preventing_cross_user_leak() -> None:
    """A SINGLETON service depending on a REQUEST provider bubbles to REQUEST scope safely."""

    @Injectable(scope=Scope.REQUEST)
    class TenantContext:
        def __init__(self) -> None:
            self.tenant: str = "unset"

    @Injectable(scope=Scope.SINGLETON)  # Captive! Must auto-bubble to REQUEST
    class OrdersService:
        def __init__(self, ctx: TenantContext) -> None:
            self.ctx = ctx

    @Controller("/orders")
    class OrdersController:
        def __init__(self, svc: OrdersService, ctx: TenantContext) -> None:
            self._svc = svc
            self._ctx = ctx

        @Get("/whoami")
        async def whoami(self, tenant: str = Query(...)) -> dict[str, Any]:
            self._ctx.tenant = tenant
            return {
                "service_tenant": self._svc.ctx.tenant,
                "same_instance": self._svc.ctx is self._ctx,
                "ctx_id": id(self._ctx),
            }

    @Module(controllers=[OrdersController], providers=[TenantContext, OrdersService])
    class CaptiveModule:
        pass

    app = AppFactory.create(CaptiveModule)
    with TestClient(app.get_fastapi_instance()) as client:
        r_alice = client.get("/orders/whoami?tenant=alice").json()
        r_bob = client.get("/orders/whoami?tenant=bob").json()

        assert r_alice["service_tenant"] == "alice"
        assert r_alice["same_instance"] is True
        assert r_bob["service_tenant"] == "bob"
        assert r_bob["same_instance"] is True
        assert r_alice["ctx_id"] != r_bob["ctx_id"]


def test_captive_dependency_strict_scopes_raises_at_boot() -> None:
    @Injectable(scope=Scope.REQUEST)
    class ReqDep:
        pass

    @Injectable(scope=Scope.SINGLETON)
    class BadSingleton:
        def __init__(self, dep: ReqDep) -> None:
            self.dep = dep

    @Module(providers=[ReqDep, BadSingleton])
    class StrictMod:
        pass

    with pytest.raises(ScopeViolationException, match="Captive dependency detected"):
        AppFactory.create(StrictMod, strict_scopes=True)


def test_async_factory_inject_annotated_multi_existing_and_optional() -> None:
    """Verify async FactoryProvider, Annotated[T, Inject], InjectAll, ExistingProvider, Optional."""

    class BaseCache(ABC):
        @abstractmethod
        def get_url(self) -> str: ...

    @Injectable()
    class RedisCache(BaseCache):
        def __init__(self, url: Annotated[str, Inject("REDIS_URL")]) -> None:
            self._url = url

        def get_url(self) -> str:
            return self._url

    class UnregisteredTracer:
        pass

    async def async_secret_factory(url: str) -> dict[str, str]:
        await asyncio.sleep(0.005)
        return {"vault_secret": f"secret-for-{url}"}

    @Injectable()
    class PluginConsumer:
        def __init__(
            self,
            cache: BaseCache,
            redis_direct: RedisCache,
            vault: Annotated[dict[str, str], Inject("VAULT_CFG")],
            plugins: Annotated[list[str], InjectAll("APP_PLUGINS")],
            tracer: UnregisteredTracer | None,
            retries: int = 3,
        ) -> None:
            self.cache = cache
            self.redis_direct = redis_direct
            self.vault = vault
            self.plugins = plugins
            self.tracer = tracer
            self.retries = retries

    @Controller("/advanced-di")
    class AdvancedDiController:
        def __init__(self, consumer: PluginConsumer) -> None:
            self._c = consumer

        @Get("/")
        async def inspect_di(self) -> dict[str, Any]:
            return {
                "url": self._c.cache.get_url(),
                "aliased_same_singleton": self._c.cache is self._c.redis_direct,
                "vault": self._c.vault["vault_secret"],
                "plugins": self._c.plugins,
                "tracer_is_none": self._c.tracer is None,
                "retries": self._c.retries,
            }

    dyn_plugins = DynamicModule(
        module=type("PluginMod", (), {}),
        providers=(
            ValueProvider(provide="APP_PLUGINS", use_value="analytics", multi=True),
            ValueProvider(provide="APP_PLUGINS", use_value="billing", multi=True),
        ),
        exports=("APP_PLUGINS",),
    )

    @Module(
        imports=[dyn_plugins],
        controllers=[AdvancedDiController],
        providers=[
            ValueProvider(provide="REDIS_URL", use_value="redis://localhost:6379"),
            RedisCache,
            ExistingProvider(provide=BaseCache, use_existing=RedisCache),
            FactoryProvider(
                provide="VAULT_CFG",
                use_factory=async_secret_factory,
                inject=["REDIS_URL"],
            ),
            ValueProvider(provide="APP_PLUGINS", use_value="audit", multi=True),
            PluginConsumer,
        ],
    )
    class AdvancedModule:
        pass

    app = AppFactory.create(AdvancedModule)
    with TestClient(app.get_fastapi_instance()) as client:
        res = client.get("/advanced-di/")
        assert res.status_code == 200
        assert res.json() == {
            "url": "redis://localhost:6379",
            "aliased_same_singleton": True,
            "vault": "secret-for-redis://localhost:6379",
            "plugins": ["analytics", "billing", "audit"],
            "tracer_is_none": True,
            "retries": 3,
        }


def test_unified_request_scope_across_middleware_guard_and_controller() -> None:
    """Scope.REQUEST service must resolve to the same instance in Middleware, Guard, and Ctrl."""

    @Injectable(scope=Scope.REQUEST)
    class RequestTracker:
        def __init__(self) -> None:
            self.steps: list[str] = []

    @Injectable()
    class TrackerMiddleware(NestMiddleware):
        def __init__(self, tracker: RequestTracker) -> None:
            self._tracker = tracker

        async def use(
            self,
            request: Request,
            call_next: Callable[[Request], Awaitable[Response]],
        ) -> Response:
            self._tracker.steps.append("middleware")
            resp = await call_next(request)
            resp.headers["X-Steps"] = ",".join(self._tracker.steps)
            return resp

    @Injectable()
    class TrackerGuard(CanActivate):
        def __init__(self, tracker: RequestTracker) -> None:
            self._tracker = tracker

        async def can_activate(self, context: ExecutionContext) -> bool:
            self._tracker.steps.append("guard")
            return True

    class FastRawHeaderMiddleware(PureASGIMiddleware):
        async def __call__(
            self, scope: ASGIScope, receive: Receive, send: Send, next_app: ASGIApp
        ) -> None:
            async def custom_send(message: Message) -> None:
                if message["type"] == "http.response.start":
                    headers = list(message.get("headers", []))
                    headers.append((b"x-pure-asgi", b"true"))
                    message["headers"] = headers
                await send(message)

            await next_app(scope, receive, custom_send)

    @Controller("/track")
    class TrackController:
        def __init__(self, tracker: RequestTracker) -> None:
            self._tracker = tracker

        @Post("/run")
        @UseGuards(TrackerGuard)
        async def run(self) -> dict[str, list[str]]:
            self._tracker.steps.append("controller")
            return {"steps": list(self._tracker.steps)}

        @Get("/excluded")
        async def excluded(self) -> dict[str, list[str]]:
            return {"steps": list(self._tracker.steps)}

    @Module(
        controllers=[TrackController],
        providers=[RequestTracker, TrackerMiddleware, TrackerGuard],
    )
    class TrackModule(NestModule):
        def configure(self, consumer: MiddlewareConsumer) -> None:
            (
                consumer.apply(FastRawHeaderMiddleware, TrackerMiddleware)
                .exclude("/track/excluded")
                .for_routes(TrackController, methods=[HttpMethod.POST])
            )

    app = AppFactory.create(TrackModule)
    with TestClient(app.get_fastapi_instance()) as client:
        r_post = client.post("/track/run")
        assert r_post.status_code == 200
        assert r_post.json() == {"steps": ["middleware", "guard", "controller"]}
        assert r_post.headers["X-Steps"] == "middleware,guard,controller"
        assert r_post.headers["X-Pure-ASGI"] == "true"

        # Excluded GET route skips both middlewares completely
        r_ex = client.get("/track/excluded")
        assert r_ex.status_code == 200
        assert r_ex.json() == {"steps": []}
        assert "X-Steps" not in r_ex.headers
        assert "X-Pure-ASGI" not in r_ex.headers


def test_app_prefix_version_tags_pipe_arg_types_and_global_validation_filter() -> None:
    """Verify @App(prefix, tags, version), ArgumentMetadata classification, and 422 Filter catch."""
    seen_arg_types: dict[str, str] = {}

    class InspectPipe(PipeTransform):
        async def transform(self, value: Any, metadata: ArgumentMetadata) -> Any:
            if metadata.data:
                seen_arg_types[metadata.data] = metadata.type
            return value

    class OrderBody(BaseModel):
        amount: int

    @Catch(RequestValidationError)
    class ValidationFilter(ExceptionFilter):
        async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
            return JSONResponse(status_code=400, content={"customValidationCaught": True})

    @Controller("/orders", tags=["Orders"])
    class ShopOrdersController:
        @Post("/{order_id}")
        @UsePipes(InspectPipe)
        async def create_order(
            self,
            order_id: int,
            body: OrderBody,
            coupon: str = Query(default="NONE"),
            x_client: str = Header(default="web"),
        ) -> dict[str, Any]:
            return {"order_id": order_id, "amount": body.amount, "coupon": coupon, "c": x_client}

    @App(
        name="shop",
        prefix="/shop",
        tags=["Commerce"],
        version="2",
        controllers=[ShopOrdersController],
    )
    class ShopApp:
        pass

    nest = NestAPI(api_prefix="/api")
    nest.register_app(ShopApp)
    nest.use_global_filters(ValidationFilter)

    with TestClient(nest.get_fastapi_instance()) as client:
        res = client.post("/api/v2/shop/orders/99?coupon=VIP", json={"amount": 500})
        assert res.status_code == 200
        assert seen_arg_types == {
            "order_id": "param",
            "body": "body",
            "coupon": "query",
            "x_client": "header",
        }

        schema = client.get("/openapi.json").json()
        op = schema["paths"]["/api/v2/shop/orders/{order_id}"]["post"]
        assert op["tags"] == ["Commerce", "Orders"]

        # Invalid payload caught by global @UseFilters(ValidationFilter)
        bad = client.post("/api/v2/shop/orders/99", json={"amount": "not-an-int"})
        assert bad.status_code == 400
        assert bad.json() == {"customValidationCaught": True}
