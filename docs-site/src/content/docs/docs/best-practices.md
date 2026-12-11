---
title: Best Practices
description: Architectural patterns for maximum FastAPI throughput, strict type safety, and clean domain boundaries in NestAPI v3.0.0.
---

## 1. Keep Controllers Thin & Singleton-Safe

Inject `Scope.SINGLETON` services into controllers wherever possible. NestAPI's AOT compiler pre-instantiates singleton controllers at boot and mounts routes with zero guards/interceptors onto the **Tier-0 zero-allocation fast path**.

## 2. Enable `strict_scopes=True` in CI / Production

While NestAPI automatically bubbles `Scope.REQUEST` upward to prevent captive dependencies, enabling `NestAPI(strict_scopes=True)` catches accidental `SINGLETON -> REQUEST` captures immediately at startup so hot services stay cached singletons.

## 3. Use `PureASGIMiddleware` for High-Volume or Streaming Paths

Prefer `PureASGIMiddleware` over `NestMiddleware` for telemetry, CORS, security headers, or routes serving `@Sse` streams, and scope middlewares tightly with `.exclude("/health").for_routes(OrdersController)`.

## 4. Guard Against N+1 Queries in Tests

Attach `QueryProfilerInterceptor(max_queries=15, max_duplicates=3, strict=True)` in your test suite and batch relation lookups with request-scoped `BaseDataLoader` subclasses.

## 5. Defer Side Effects Until Transaction Commit

Inside `@Transactional()` methods, always schedule emails, webhooks, and domain events using `RequestContext.on_transaction_commit(...)` or `@OnEvent(..., after_commit=True)` so rolled-back transactions never emit phantom notifications.

## 6. Derive Update & Public DTOs Instead of Duplicating Schemas

Use `UpdateUserDTO = PartialDTO(CreateUserDTO)` and `PublicUserDTO = OmitDTO(UserEntity, ("password_hash",))` to keep validation constraints DRY and prevent sensitive column leaks.
