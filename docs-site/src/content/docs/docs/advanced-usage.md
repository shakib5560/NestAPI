---
title: Advanced Usage & Ecosystem
description: Domain Signals (@OnEvent), Singleflight Cache (@Cacheable, @Idempotent), Throttling (@Throttle), WebSockets, SSE, Cron, Queues, Storage, and Auto-Admin Studio.
---

## Typed Domain Signals (`EventEmitterModule`)

Decouple domain apps cleanly without circular module imports:

```python
from dataclasses import dataclass
from nestapi_framework import EventBus, EventEmitterModule, Injectable, OnEvent

@dataclass(frozen=True)
class UserRegistered:
    user_id: int
    email: str

@Injectable()
class WelcomeListener:
    @OnEvent(UserRegistered, after_commit=True, async_background=True)
    async def send_email(self, event: UserRegistered) -> None:
        ...
```

## Singleflight Caching & Idempotency (`CacheModule`)

`@Cacheable` coalesces concurrent cold-cache misses into a single execution (preventing DB stampedes), while `@Idempotent` enforces exact-once execution via `Idempotency-Key`:

```python
from nestapi_framework import Cacheable, CacheEvict, CacheModule, Idempotent

@Cacheable(ttl=60.0, key="product:{item_id}", tags=("products",))
async def get_product(self, item_id: int): ...

@CacheEvict(tags=("products",))
async def clear_products(self): ...
```

## Rate Limiting (`ThrottlerModule`)

```python
from nestapi_framework import SkipThrottle, Throttle, ThrottlerGuard, ThrottlerModule, UseGuards

@UseGuards(ThrottlerGuard)
class AuthController:
    @Throttle(limit=5, window=60.0, key_by="ip")
    async def login(self): ...

    @SkipThrottle()
    async def health(self): ...
```

## Real-Time WebSockets & SSE Streaming

- **WebSockets:** Decorate a gateway class with `@WebSocketGateway("/ws/chat")` and handlers with `@SubscribeMessage("chat.send")`. Inject `WebSocketRoomManager` for room broadcasts. Supports Guards, Interceptors, Pipes, Filters, and Pydantic DTO validation.
- **SSE:** Decorate an async generator controller method with `@Sse("/ai/stream")` returning `SseEvent` frames with automatic proxy-safe headers (`X-Accel-Buffering: no`) and heartbeat keep-alives.

## Cron Scheduler (`ScheduleModule`) & Background Queues (`QueueModule`)

- **Cron / Intervals:** Import `ScheduleModule.for_root()` and decorate `@Injectable()` methods with `@Cron("*/5 * * * *")`, `@Interval(30)`, or `@TimeoutTask(5.0)`.
- **Queues:** Import `QueueModule.for_root()`, decorate worker classes with `@Processor("emails")` + `@Process("welcome", max_retries=3)`, and enqueue via `await queue_service.enqueue("emails", "welcome", payload)`.

## Auto-Generated Admin Studio (`AdminModule`)

```python
from nestapi_framework import AdminModule, AdminResource, ApiKeyAuthGuard, ModelAdmin

@AdminResource(model="user", schema=User, search_fields=("name", "email"))
class UserAdmin(ModelAdmin):
    pass

admin_mod = AdminModule.for_root(
    "/admin",
    resources=[UserAdmin],
    auth_guard=ApiKeyAuthGuard("admin-secret"),
)
```

Visit `/admin/` for the built-in zero-build Admin Studio SPA and `/admin/api/models` for the REST CRUD API.

## File Storage (`StorageModule`) & Management Commands (`@Command`)

- **`StorageModule.for_root(base_dir="./storage")`** exports `StorageService` (`put`, `get`, `delete`, `exists`, `url`) with path-traversal protection.
- **`@Command("users:seed-admin")`** registers DI-managed CLI tasks executed via `nestapi run users:seed-admin`.
