"""Tests for NestAPI v3.0 Milestone 4: Domain Signals, Singleflight Cache, Throttler, Idempotent."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nestapi_framework import (
    AppFactory,
    BaseRepository,
    Controller,
    Get,
    Injectable,
    Module,
    Post,
    PrismaModule,
    PrismaService,
    Transactional,
    UseGuards,
)
from nestapi_framework.cache import Cacheable, CacheEvict, CacheModule, Idempotent
from nestapi_framework.database import DevFallbackPrismaClient
from nestapi_framework.events import EventBus, EventEmitterModule, OnEvent
from nestapi_framework.throttler import SkipThrottle, Throttle, ThrottlerGuard, ThrottlerModule
from nestapi_framework.typing import RequestDTO


@dataclass(frozen=True)
class OrderPlacedEvent:
    order_id: int
    amount: float


def test_event_bus_priority_background_and_after_commit() -> None:
    log: list[str] = []

    class CreateOrderDTO(RequestDTO):
        amount: float

    @Injectable()
    class OrderRepo(BaseRepository[dict[str, Any], CreateOrderDTO, RequestDTO]):
        def __init__(self, prisma: PrismaService) -> None:
            super().__init__(prisma, "order")

    @Injectable()
    class NotificationListener:
        @OnEvent(OrderPlacedEvent, priority=10)
        async def high_priority(self, event: OrderPlacedEvent) -> None:
            log.append(f"p10:{event.order_id}")

        @OnEvent(OrderPlacedEvent, priority=1)
        async def low_priority(self, event: OrderPlacedEvent) -> None:
            log.append(f"p1:{event.order_id}")

        @OnEvent(OrderPlacedEvent, after_commit=True)
        async def post_commit_email(self, event: OrderPlacedEvent) -> None:
            log.append(f"email_after_commit:{event.order_id}")

        @OnEvent("analytics.track", async_background=True)
        async def bg_track(self, payload: dict[str, Any]) -> None:
            await asyncio.sleep(0.005)
            log.append(f"bg:{payload['tag']}")

    @Injectable()
    class OrderFacade:
        def __init__(self, repo: OrderRepo, events: EventBus) -> None:
            self._repo = repo
            self._events = events

        @Transactional()
        async def place_order(self, amount: float, *, fail: bool = False) -> dict[str, Any]:
            rec = await self._repo.create(CreateOrderDTO(amount=amount))
            await self._events.emit(OrderPlacedEvent(order_id=rec["id"], amount=amount))
            if fail:
                raise RuntimeError("Card declined")
            return rec

    @Module(
        imports=[
            PrismaModule.for_root(client_factory=lambda: DevFallbackPrismaClient()),
            EventEmitterModule.for_root(),
        ],
        providers=[OrderRepo, NotificationListener, OrderFacade],
    )
    class EventsAppModule:
        pass

    app = AppFactory.create(EventsAppModule)

    with TestClient(app.get_fastapi_instance()):
        facade = app.resolve(OrderFacade)
        bus = app.resolve(EventBus)

        async def _run() -> None:
            # 1. Failed tx runs in-tx priority listeners, but NEVER fires after_commit listener!
            with pytest.raises(RuntimeError, match="Card declined"):
                await facade.place_order(99.0, fail=True)
            assert log == ["p10:1", "p1:1"]
            log.clear()

            # 2. Committed tx fires priority listeners AND after_commit email listener!
            rec = await facade.place_order(150.0, fail=False)
            oid = rec["id"]
            assert log == [f"p10:{oid}", f"p1:{oid}", f"email_after_commit:{oid}"]

            # 3. Background async listener
            await bus.emit("analytics.track", {"tag": "checkout"})
            await asyncio.sleep(0.02)
            assert "bg:checkout" in log

        asyncio.run(_run())


@pytest.mark.asyncio
async def test_cacheable_singleflight_coalescing_and_tag_eviction() -> None:
    db_hits = 0

    @Injectable()
    class CatalogService:
        @Cacheable(ttl=60.0, key="item:{item_id}", tags=("catalog",))
        async def fetch_item(self, item_id: int) -> dict[str, int]:
            nonlocal db_hits
            db_hits += 1
            await asyncio.sleep(0.015)
            return {"id": item_id, "hits": db_hits}

        @CacheEvict(tags=("catalog",))
        async def reset_catalog(self) -> None:
            return None

    @Module(
        imports=[CacheModule.for_root()],
        providers=[CatalogService],
    )
    class CacheTestModule:
        pass

    app = AppFactory.create(CacheTestModule)
    svc = app.resolve(CatalogService)

    # Fire 20 concurrent calls for item 42 — Singleflight must coalesce into 1 loader call!
    results = await asyncio.gather(*(svc.fetch_item(42) for _ in range(20)))
    assert db_hits == 1
    assert all(r == {"id": 42, "hits": 1} for r in results)

    # Evict tag -> next call recomputes
    await svc.reset_catalog()
    refreshed = await svc.fetch_item(42)
    assert db_hits == 2
    assert refreshed["hits"] == 2


def test_throttler_guard_and_idempotency_interceptor() -> None:
    charge_executions = 0

    @Controller("/payments")
    @UseGuards(ThrottlerGuard)
    class PaymentsController:
        @Post("/charge")
        @Idempotent(ttl=300.0)
        @Throttle(limit=2, window=60.0)
        async def charge(self) -> dict[str, int]:
            nonlocal charge_executions
            charge_executions += 1
            return {"chargeNumber": charge_executions}

        @Get("/unlimited")
        @SkipThrottle()
        async def unlimited(self) -> dict[str, bool]:
            return {"unlimited": True}

    @Module(
        imports=[
            CacheModule.for_root(),
            ThrottlerModule.for_root(limit=2, window=60.0),
        ],
        controllers=[PaymentsController],
    )
    class PaymentsModule:
        pass

    app = AppFactory.create(PaymentsModule)
    with TestClient(app.get_fastapi_instance()) as client:
        # 1st charge with Idempotency-Key executes handler
        r1 = client.post("/payments/charge", headers={"Idempotency-Key": "idem-abc"})
        assert r1.status_code == 200
        assert r1.json() == {"chargeNumber": 1}
        assert r1.headers["X-RateLimit-Limit"] == "2"
        assert r1.headers["X-RateLimit-Remaining"] == "1"
        assert "X-Idempotent-Replayed" not in r1.headers

        # 2nd charge with SAME Idempotency-Key replays cached result without re-charging!
        r2 = client.post("/payments/charge", headers={"Idempotency-Key": "idem-abc"})
        assert r2.status_code == 200
        assert r2.json() == {"chargeNumber": 1}
        assert charge_executions == 1
        assert r2.headers["X-Idempotent-Replayed"] == "true"

        # 3rd request exceeds @Throttle(limit=2, window=60) -> 429 Too Many Requests + Retry-After
        r3 = client.post("/payments/charge", headers={"Idempotency-Key": "idem-new"})
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers

        # @SkipThrottle() route still succeeds
        for _ in range(4):
            assert client.get("/payments/unlimited").status_code == 200
