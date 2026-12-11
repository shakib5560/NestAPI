"""Tests for NestAPI v3.0 Milestone 5: WebSockets, SSE, Cron, Queues, Health, Storage, Testing."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import Request, Response, WebSocket
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from nestapi_framework import (
    AppFactory,
    BadRequestException,
    CanActivate,
    Controller,
    ExecutionContext,
    Get,
    Injectable,
    Module,
    NestAPI,
    NestMiddleware,
    PrismaModule,
    UseGuards,
)
from nestapi_framework.database import DevFallbackPrismaClient
from nestapi_framework.queues import Job, Process, Processor, QueueModule, QueueService
from nestapi_framework.schedule import (
    CronExpression,
    Interval,
    ScheduleModule,
    TimeoutTask,
)
from nestapi_framework.storage import StorageModule, StorageService
from nestapi_framework.streaming import Sse, SseEvent
from nestapi_framework.terminus import (
    HealthIndicator,
    HealthIndicatorResult,
    MemoryHealthIndicator,
    PrismaHealthIndicator,
    TerminusModule,
)
from nestapi_framework.testing import Test
from nestapi_framework.websockets import (
    OnGatewayConnection,
    OnGatewayDisconnect,
    SubscribeMessage,
    WebSocketGateway,
    WebSocketRoomManager,
)


def test_websocket_gateway_guards_dto_and_rooms() -> None:
    lifecycle: list[str] = []

    class ChatMsgDTO(BaseModel):
        room: str
        text: str

    class WsTokenGuard(CanActivate):
        async def can_activate(self, context: ExecutionContext) -> bool:
            ws = context.switch_to_ws().get_client()
            return ws.query_params.get("token") == "ok"

    @WebSocketGateway("/ws/chat")
    @UseGuards(WsTokenGuard)
    class ChatGateway(OnGatewayConnection, OnGatewayDisconnect):
        def __init__(self, rooms: WebSocketRoomManager) -> None:
            self._rooms = rooms

        async def handle_connection(self, client: WebSocket) -> None:
            lifecycle.append("connected")

        async def handle_disconnect(self, client: WebSocket) -> None:
            self._rooms.leave_all(client)
            lifecycle.append("disconnected")

        @SubscribeMessage("chat.join")
        async def on_join(self, client: WebSocket, data: dict[str, str]) -> dict[str, Any]:
            self._rooms.join_room(data["room"], client)
            return {"joined": data["room"]}

        @SubscribeMessage("chat.send")
        async def on_send(self, payload: ChatMsgDTO) -> dict[str, Any]:
            return {"echo": payload.text, "room": payload.room}

    @Module(
        providers=[WebSocketRoomManager],
        gateways=[ChatGateway],
    )
    class ChatModule:
        pass

    app = AppFactory.create(ChatModule)
    with TestClient(app.get_fastapi_instance()) as client:
        # Unauthorized WS closes with 1008
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/chat?token=bad"):
            pass

        # Authorized WS connects, joins room, sends typed DTO frame
        with client.websocket_connect("/ws/chat?token=ok") as ws:
            ws.send_json({"event": "chat.join", "data": {"room": "general"}})
            assert ws.receive_json() == {"event": "chat.join", "data": {"joined": "general"}}

            ws.send_json({"event": "chat.send", "data": {"room": "general", "text": "hello!"}})
            assert ws.receive_json() == {
                "event": "chat.send",
                "data": {"echo": "hello!", "room": "general"},
            }

    assert lifecycle == ["connected", "disconnected"]


def test_sse_streaming_endpoint_behind_nest_middleware() -> None:
    @Injectable()
    class TagMiddleware(NestMiddleware):
        async def use(
            self,
            request: Request,
            call_next: Callable[[Request], Awaitable[Response]],
        ) -> Response:
            resp = await call_next(request)
            resp.headers["X-Stream-Tagged"] = "yes"
            return resp

    @Controller("/ai")
    class AiController:
        @Sse("/stream", heartbeat=None)
        async def stream_tokens(self) -> AsyncIterator[SseEvent]:
            for idx, tok in enumerate(["Hello", "NestAPI", "v3"]):
                yield SseEvent(data={"token": tok}, event="token", id=str(idx))

    @Module(controllers=[AiController], providers=[TagMiddleware])
    class AiModule:
        pass

    nest = NestAPI().register_app(AiModule).register_middleware(TagMiddleware, routes=["*"])
    with TestClient(nest.get_fastapi_instance()) as client:
        resp = client.get("/ai/stream")
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        assert resp.headers["X-Stream-Tagged"] == "yes"
        assert "event: token" in resp.text
        assert '"NestAPI"' in resp.text


def test_cron_expression_and_scheduler_interval_timeout() -> None:
    expr = CronExpression("*/15 9-17 * * 1-5")
    t0 = datetime(2026, 12, 11, 9, 10, tzinfo=UTC)  # Friday
    nxt = expr.next_run(t0)
    assert nxt == datetime(2026, 12, 11, 9, 15, tzinfo=UTC)
    assert expr.matches(nxt) is True

    ticks: list[str] = []

    @Injectable()
    class HeartbeatWorker:
        @Interval(0.015, name="fast-tick")
        async def on_tick(self) -> None:
            ticks.append("interval")

        @TimeoutTask(0.01, name="boot-once")
        async def on_boot_once(self) -> None:
            ticks.append("timeout")

    @Module(imports=[ScheduleModule.for_root()], providers=[HeartbeatWorker])
    class SchedMod:
        pass

    app = AppFactory.create(SchedMod)
    with TestClient(app.get_fastapi_instance()):
        import time

        time.sleep(0.06)

    assert "timeout" in ticks
    assert "interval" in ticks


@pytest.mark.asyncio
async def test_queue_module_retries_and_dead_letter() -> None:
    processed: list[str] = []
    flaky_attempts = 0

    @Injectable()
    @Processor("emails", concurrency=2)
    class EmailProcessor:
        @Process("welcome", max_retries=2, backoff=0.005)
        async def send_welcome(self, payload: dict[str, str]) -> str:
            nonlocal flaky_attempts
            flaky_attempts += 1
            if flaky_attempts == 1:
                raise RuntimeError("SMTP transient error")
            processed.append(payload["to"])
            return "sent"

        @Process("always-fail", max_retries=1, backoff=0.005)
        async def fail_job(self, job: Job) -> None:
            raise ValueError(f"Broken job {job.name}")

    @Module(imports=[QueueModule.for_root()], providers=[EmailProcessor])
    class QueueAppMod:
        pass

    app = AppFactory.create(QueueAppMod)
    # Run inside lifespan so workers start and stop cleanly
    lifespan = app.get_fastapi_instance().router.lifespan_context
    async with lifespan(app.get_fastapi_instance()):
        q_svc = app.resolve(QueueService)
        j1 = await q_svc.enqueue("emails", "welcome", {"to": "dev@nestapi.io"})
        j2 = await q_svc.enqueue("emails", "always-fail", {})
        await q_svc.drain("emails", timeout=2.0)

        assert j1.status == "completed"
        assert j1.attempts == 2
        assert processed == ["dev@nestapi.io"]

        assert j2.status == "dead_letter"
        assert len(q_svc.dead_letters) == 1
        assert q_svc.dead_letters[0].id == j2.id


def test_terminus_health_checks_and_503_on_down_indicator() -> None:
    class FailingIndicator(HealthIndicator):
        name = "redis"

        async def check(self) -> HealthIndicatorResult:
            return HealthIndicatorResult(name=self.name, status="down", details={"err": "timeout"})

    @Module(
        imports=[
            PrismaModule.for_root(client_factory=lambda: DevFallbackPrismaClient()),
            TerminusModule.for_root(
                indicators=[PrismaHealthIndicator(), MemoryHealthIndicator(max_rss_mb=4096.0)]
            ),
        ]
    )
    class HealthyApp:
        pass

    with TestClient(AppFactory.create(HealthyApp).get_fastapi_instance()) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        r_ready = client.get("/health/ready")
        assert r_ready.status_code == 200
        assert r_ready.json()["status"] == "ok"
        assert "database" in r_ready.json()["info"]

    @Module(imports=[TerminusModule.for_root(indicators=[FailingIndicator()])])
    class DegradedApp:
        pass

    with TestClient(AppFactory.create(DegradedApp).get_fastapi_instance()) as client:
        r_down = client.get("/health/ready")
        assert r_down.status_code == 503
        assert "redis" in r_down.json()["error"]


@pytest.mark.asyncio
async def test_storage_module_local_fs_and_traversal_protection(tmp_path: Path) -> None:
    @Module(imports=[StorageModule.for_root(base_dir=tmp_path, base_url="/files")])
    class StoreMod:
        pass

    app = AppFactory.create(StoreMod)
    storage = app.resolve(StorageService)

    url = await storage.put("avatars/u1.txt", b"hello-storage")
    assert url == "/files/avatars/u1.txt"
    assert await storage.exists("avatars/u1.txt") is True
    assert await storage.get("avatars/u1.txt") == b"hello-storage"
    assert await storage.delete("avatars/u1.txt") is True
    assert await storage.exists("avatars/u1.txt") is False

    with pytest.raises(BadRequestException, match="traversal"):
        await storage.put("../../etc/passwd", b"nope")


@pytest.mark.asyncio
async def test_testing_module_provider_and_guard_overrides() -> None:
    @Injectable()
    class RealPaymentGateway:
        def charge(self) -> str:
            return "real-stripe"

    @Injectable()
    class StrictGuard(CanActivate):
        async def can_activate(self, context: ExecutionContext) -> bool:
            return False

    @Controller("/checkout")
    @UseGuards(StrictGuard)
    class CheckoutController:
        def __init__(self, gw: RealPaymentGateway) -> None:
            self._gw = gw

        @Get("/pay")
        async def pay(self) -> dict[str, str]:
            return {"gateway": self._gw.charge()}

    @Module(controllers=[CheckoutController], providers=[RealPaymentGateway, StrictGuard])
    class CheckoutMod:
        pass

    class FakeGateway:
        def charge(self) -> str:
            return "mock-gateway"

    class AllowAllGuard(CanActivate):
        async def can_activate(self, context: ExecutionContext) -> bool:
            return True

    mod = await (
        Test.create_testing_module(imports=[CheckoutMod])
        .override_provider(RealPaymentGateway)
        .use_value(FakeGateway())
        .override_guard(StrictGuard)
        .use_value(AllowAllGuard())
        .compile()
    )

    assert mod.get(RealPaymentGateway).charge() == "mock-gateway"
    with mod.create_client() as client:
        res = client.get("/checkout/pay")
        assert res.status_code == 200
        assert res.json() == {"gateway": "mock-gateway"}
