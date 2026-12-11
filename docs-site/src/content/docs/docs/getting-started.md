---
title: Introduction & Overview
description: What NestAPI v3.0.0 is, why it exists, verified capabilities, and planned roadmap.
---

**NestAPI** (`nestapi-framework` v3.0.0) is a modern Python 3.11+ backend framework built on **FastAPI**, **Starlette**, **Pydantic v2**, and **Prisma ORM**.

It combines:
- **Django's developer ergonomics:** `src/apps/<domain>/` modular apps, batteries-included generators, `@Command` management tasks, `nestapi shell`, and an auto-generated `/admin` Studio.
- **NestJS's enterprise OOP architecture:** `@App`, `@Module`, `@Global`, `DynamicModule`, `@Controller`, `@Injectable`, Guards, Pure-ASGI Middleware, Interceptors, Pipes, Exception Filters, `@WebSocketGateway`, and `Test.create_testing_module()`.
- **FastAPI's raw async performance:** Boot-time AOT DI compilation (`CompiledInjectionPlan`), `O(V + E)` reverse-DAG scope coloring, Radix-Trie pure-ASGI middleware, and Tier-0 zero-allocation route dispatch.

## Verified Feature Status

| Capability | Status |
|---|---|
| AOT DI Container, `Inject`/`InjectAll`, `ExistingProvider`, `async` factories, `for_root_async` | **Implemented (v3.0.0)** |
| `O(V + E)` Reverse-DAG Captive Dependency Protection & `strict_scopes` | **Implemented (v3.0.0)** |
| Pure-ASGI Radix-Trie Middleware Engine & Tier-0 Zero-Overhead Routing | **Implemented (v3.0.0)** |
| Prisma Suite (`PrismaModule`, `BaseRepository` soft-delete & multi-tenancy, `PrismaFilterSet`, `@Transactional` savepoints, `BaseDataLoader`, `QueryProfilerInterceptor`, `PrismaFactory`) | **Implemented (v3.0.0)** |
| Hardened Auth (`JwtModule` with `typ`/`jti`/rotation, `PasswordService`, `RolesGuard`, `PermissionsGuard`, `PoliciesGuard`, `ApiKeyAuthGuard`, Swagger `SecurityScheme`) | **Implemented (v3.0.0)** |
| Parameter Decorators (`CurrentUser`, `CurrentUserAs`, `CurrentTenant`, `ClientIp`, `RequestId`, `create_param_decorator`) | **Implemented (v3.0.0)** |
| DTO Mapped Types (`RequestDTO`, `ResponseDTO`, `PartialDTO`, `PickDTO`, `OmitDTO`) & Typed `ConfigModule.for_root(schema=...)` | **Implemented (v3.0.0)** |
| Signals (`@OnEvent`), Singleflight Cache (`@Cacheable`, `@Idempotent`), Throttling (`@Throttle`) | **Implemented (v3.0.0)** |
| `@WebSocketGateway`, `@Sse`, `ScheduleModule`, `QueueModule`, `TerminusModule`, `StorageModule`, `AdminModule`, `Test.create_testing_module()` | **Implemented (v3.0.0)** |
| Official Redis / S3 Distributed Adapters, `SecurityModule` (Helmet/CSP), `MailModule`, `TelemetryModule` | **Planned (v3.1+)** |

## Quick Start

```bash
pip install nestapi-framework
nestapi new my-api --db sqlite
cd my-api
nestapi dev
```

Open `http://127.0.0.1:8000/docs` for interactive Swagger UI.
