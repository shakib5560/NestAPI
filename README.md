<div align="center">
  <img src="https://raw.githubusercontent.com/shakib5560/NestAPI/main/nestapi.svg" alt="NestAPI Logo" width="96" height="71" />
  <h1>NestAPI Framework</h1>
  <p><strong>Django-inspired domain apps. NestJS-inspired OOP architecture. FastAPI speed. Super-powered Prisma ORM.</strong></p>

  <p>
    <a href="https://pypi.org/project/nestapi-framework/"><img src="https://img.shields.io/pypi/v/nestapi-framework?color=10b981&style=flat-square&cacheSeconds=300" alt="PyPI" /></a>
    <a href="https://pypi.org/project/nestapi-framework/"><img src="https://img.shields.io/pypi/pyversions/nestapi-framework?style=flat-square" alt="Python 3.11+" /></a>
    <a href="https://nestapi-org.github.io/"><img src="https://img.shields.io/badge/docs-nestapi--org.github.io-10b981?style=flat-square" alt="Documentation" /></a>
    <a href="https://github.com/shakib5560/NestAPI/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT License" /></a>
  </p>

  <p>
    <a href="https://nestapi-org.github.io/">Official Documentation</a> ·
    <a href="https://pypi.org/project/nestapi-framework/">PyPI Package</a> ·
    <a href="https://github.com/shakib5560/NestAPI">GitHub Repository</a> ·
    <a href="https://github.com/shakib5560/NestAPI/blob/main/CHANGELOG.md">Changelog</a>
  </p>
</div>

---

## Why NestAPI?

FastAPI gives Python developers industry-leading async throughput, Pydantic v2 validation, and automatic OpenAPI docs—but leaves project architecture, dependency injection, database transactions, caching, queues, and auth up to every team to reinvent.

**NestAPI v3.0.1** bridges that gap without sacrificing FastAPI's speed:

- **Boot-Time AOT Compilation (`O(1)` Hot Path):** Constructor reflection (`inspect.signature` + `get_type_hints`), dependency graph validation, `O(V + E)` reverse-DAG scope coloring, and Radix-Trie middleware matching happen **once at startup**. Plain singleton controllers execute via a Tier-0 fast path with zero per-request reflection or closure overhead.
- **Django-Style Domain Apps (`src/apps/`):** Organize features as self-contained `@App` packages with auto-registration, schema-synced CRUD generators, `@Command` CLI tasks, `nestapi shell`, and an auto-generated `/admin` Data Studio.
- **NestJS OOP Modularity:** Strict `@Module` encapsulation, `@Global()` modules, `DynamicModule` / `for_root_async`, `@Injectable`, Guards, Pure-ASGI Middleware, Interceptors, Pipes, Exception Filters, `@WebSocketGateway`, `@Sse`, and `Test.create_testing_module()`.
- **Super-Powered Prisma ORM:** Lifecycle-managed `PrismaService`, transparent `PrismaClientProxy`, `BaseRepository` with soft-delete and multi-tenancy, `PrismaFilterSet` + `O(1)` cursor pagination, `@Transactional()` with SQL `SAVEPOINT`s and `on_transaction_commit` hooks, `BaseDataLoader`, `QueryProfilerInterceptor`, and `PrismaFactory`.

---

## Feature Alignment & Roadmap Status

| Capability | Status | Details |
|---|---|---|
| AOT DI Container, Scopes & Reverse-DAG Captive Detection | **Implemented (v3.0.1)** | `CompiledInjectionPlan`, `Scope.SINGLETON`/`REQUEST`/`TRANSIENT`, `async` `FactoryProvider`, `Inject`, `InjectAll`, `ExistingProvider`, `DynamicModule` |
| Pure-ASGI Radix-Trie Middleware & Tier-0 Routing | **Implemented (v3.0.1)** | Replaces `BaseHTTPMiddleware`; unified `RequestContext` cache; `.exclude()` & HTTP method matching |
| Super-Powered Prisma Suite & Dev Fallback | **Implemented (v3.0.1)** | `PrismaModule`, `PrismaService(dev_fallback=True)`, `BaseRepository` (soft-delete + tenant scoping), `PrismaFilterSet`, `@Transactional` (`SAVEPOINT`s), `BaseDataLoader`, `QueryProfilerInterceptor`, `PrismaFactory` |
| Auth, RBAC, ABAC & Automatic OpenAPI Security | **Implemented (v3.0.1)** | `JwtModule` (`typ` access/refresh separation, `jti` revocation, rotation), `PasswordService` (`scrypt`), `RolesGuard`, `PermissionsGuard`, `PoliciesGuard`, `ApiKeyAuthGuard`, Swagger `BearerAuth`/`ApiKeyAuth` |
| Signals, Singleflight Cache, Throttling & Idempotency | **Implemented (v3.0.1)** | `EventEmitterModule` (`@OnEvent`, `after_commit`), `CacheModule` (`@Cacheable`, `@CacheEvict`, `@Idempotent`), `ThrottlerModule` (`@Throttle`) |
| Real-Time, Queues, Cron, Health, Storage & Testing | **Implemented (v3.0.1)** | `@WebSocketGateway`, `@Sse`, `ScheduleModule` (`@Cron`), `QueueModule` (`@Processor`), `TerminusModule`, `StorageModule` (`LocalFileStorage`), `Test.create_testing_module()` |
| Auto-Admin Studio & Next-Gen CLI | **Implemented (v3.0.1)** | `AdminModule.for_root("/admin")`, `nestapi new`, `g resource --fields`, `g from-schema`, `routes`, `doctor`, `shell`, `run`, `db seed` |
| Redis Distributed Adapters (Cache, Throttle, Queue, WS) | **Planned (v3.1+)** | Pluggable backend protocols (`CacheBackend`, `QueueBackend`, `StorageBackend`) are implemented; official Redis/S3 driver packages are planned |
| `SecurityModule` (Helmet/CSP), `MailModule`, `TelemetryModule` | **Planned (v3.1+)** | Planned production observability, mail, and security header modules |

---

## Installation

Requires **Python 3.11+**.

```bash
# Core framework (FastAPI, Uvicorn, Pydantic v2, Typer, Rich)
pip install nestapi-framework

# With Prisma ORM support
pip install "nestapi-framework[prisma]"

# With JWT authentication support (PyJWT)
pip install "nestapi-framework[jwt]"

# With high-speed orjson serialization
pip install "nestapi-framework[fast]"

# Install all optional extras (prisma, jwt, fast, redis)
pip install "nestapi-framework[all]"
```

---

## Quick Start

### 1. Scaffold a New Project with the CLI

```bash
nestapi new my-saas --db postgresql
cd my-saas
nestapi dev
```

Generate a full CRUD domain app synced directly with `prisma/schema.prisma`:

```bash
nestapi g resource products --crud --fields "name:str price:float in_stock:bool description:str?"
nestapi routes
nestapi doctor
```

### 2. Minimal Programmatic Application

```python
from __future__ import annotations

from nestapi_framework import (
    App,
    Controller,
    CurrentUser,
    Get,
    Injectable,
    JwtAuthGuard,
    JwtModule,
    NestAPI,
    Post,
    Public,
    RequestDTO,
    UseGuards,
)


class CreateNoteDTO(RequestDTO):
    title: str
    body: str


@Injectable()
class NotesService:
    def __init__(self) -> None:
        self._notes: list[dict[str, str]] = []

    async def list_notes(self) -> list[dict[str, str]]:
        return self._notes

    async def create_note(self, dto: CreateNoteDTO, author: str) -> dict[str, str]:
        note = {"title": dto.title, "body": dto.body, "author": author}
        self._notes.append(note)
        return note


@Controller("/notes", tags=["Notes"], version="1")
@UseGuards(JwtAuthGuard)
class NotesController:
    def __init__(self, notes: NotesService) -> None:
        self._notes = notes

    @Get("/")
    @Public()
    async def list_all(self) -> list[dict[str, str]]:
        return await self._notes.list_notes()

    @Post("/", status_code=201)
    async def create(self, body: CreateNoteDTO, user: CurrentUser) -> dict[str, str]:
        return await self._notes.create_note(body, author=user["sub"])


@App(name="notes", controllers=[NotesController], providers=[NotesService])
class NotesApp:
    pass


nest_app = (
    NestAPI(title="Notes API", api_prefix="/api", fast_json=True)
    .register_shared_modules(JwtModule.for_root(secret="change-me", is_global=True))
    .register_apps([NotesApp])
)
fastapi_app = nest_app.get_fastapi_instance()
```

---

## Project Architecture & Folder Structure

Running `nestapi new my-project` generates a clean hybrid layout combining Django domain apps with NestJS shared infrastructure:

```text
my-project/
├── prisma/
│   └── schema.prisma              # Prisma schema (synced by `nestapi g resource --fields`)
├── src/
│   ├── main.py                    # ASGI entrypoint (`fastapi_app`)
│   ├── app.py                     # NestAPI registration, shared modules & global hooks
│   ├── config/
│   │   ├── environment.py         # Typed environment settings
│   │   └── settings.py            # Global ConfigModule.for_root()
│   ├── database/
│   │   ├── database.py            # Global DatabaseModule exporting DatabaseService & PrismaService
│   │   ├── prisma_service.py      # DatabaseService(PrismaService) with dev_fallback=True
│   │   └── prisma_client.py       # Prisma client helper
│   ├── common/
│   │   ├── guards/                # Reusable CanActivate guards
│   │   ├── middleware/            # Pure-ASGI / NestMiddleware classes
│   │   ├── interceptors/          # AOP interceptors
│   │   ├── pipes/                 # Validation/transformation pipes
│   │   └── filters/               # Global ExceptionFilters
│   └── apps/
│       └── users/                 # Self-contained domain app
│           ├── app.py             # @App(name="users", controllers=[...], providers=[...])
│           ├── controller.py      # @Controller("/users")
│           ├── service.py         # @Injectable() business logic using PrismaService
│           ├── dto/               # Request/Update Pydantic DTOs
│           ├── entities/          # Domain response schemas
│           └── tests/             # App-scoped integration tests
├── tests/
│   └── test_app.py
├── .env
└── pyproject.toml
```

---

## Core Capabilities

### AOT Dependency Injection & Scopes

```python
from typing import Annotated
from nestapi_framework import (
    ExistingProvider,
    FactoryProvider,
    Inject,
    InjectAll,
    Injectable,
    Module,
    Scope,
    ValueProvider,
)


@Injectable(scope=Scope.SINGLETON)
class BillingService:
    def __init__(
        self,
        api_key: Annotated[str, Inject("STRIPE_KEY")],
        hooks: Annotated[list[object], InjectAll("BILLING_HOOKS")],
    ) -> None:
        self._api_key = api_key
        self._hooks = hooks
```

- Supports `Scope.SINGLETON`, `Scope.REQUEST`, `Scope.TRANSIENT`, `async def` `FactoryProvider`, `ExistingProvider`, `DynamicModule`, and `.for_root_async(...)`.
- Reverse-DAG scope coloring automatically bubbles `Scope.REQUEST` upward to prevent captive-dependency data leaks across users (or raises `ScopeViolationException` with `strict_scopes=True`).

### Super-Powered Prisma ORM & Transactions

```python
from nestapi_framework import (
    BaseRepository,
    FilterField,
    Injectable,
    OffsetPageQuery,
    PrismaFilterSet,
    PrismaService,
    Propagation,
    RequestContext,
    SearchField,
    SortField,
    Transactional,
)


class ProductFilter(PrismaFilterSet):
    search: str | None = SearchField(fields=("name", "description"))
    min_price: float | None = FilterField(field="price", op="gte")
    sort: str | None = SortField(allowed=("price", "created_at"), default="-created_at")


@Injectable()
class ProductRepository(BaseRepository[dict, CreateProductDTO, UpdateProductDTO]):
    def __init__(self, prisma: PrismaService) -> None:
        super().__init__(prisma, "product", soft_delete=True, tenant_field="tenant_id")


@Injectable()
class CheckoutService:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    @Transactional(propagation=Propagation.REQUIRED)
    async def purchase(self, product_id: int) -> None:
        item = await self._products.find_one_or_fail(product_id)
        RequestContext.on_transaction_commit(lambda: print(f"Purchased {item['id']}"))
```

- Supports `Propagation.REQUIRED`, `Propagation.NESTED` (SQL `SAVEPOINT`s), and `Propagation.REQUIRES_NEW`.
- Pair with `BaseDataLoader` (bounded `max_batch_size` tick coalescing) and `QueryProfilerInterceptor` (`X-DB-Query-Count`, `Server-Timing`, and strict N+1 detection).

### Typed Environment Configuration

```python
from pydantic import BaseModel
from nestapi_framework import ConfigModule


class AppSettings(BaseModel):
    app_env: str = "development"
    database_url: str
    jwt_secret: str


config_module = ConfigModule.for_root(env_file=".env", schema=AppSettings, is_global=True)
```

### Authentication, RBAC & ABAC

- **`JwtModule.for_root(...)` / `for_root_async(...)`**: Signs access (`typ="access"`) and refresh (`typ="refresh"`) tokens with `iat` and `jti` claims, prevents refresh-as-access token confusion, supports `rotate_refresh_token()` and `revoke_token()`.
- **`PasswordService`**: Zero-dependency memory-hard `scrypt` hashing and constant-time verification.
- **`RolesGuard`, `PermissionsGuard`, `PoliciesGuard`, `ApiKeyAuthGuard`**: Combine with `@Roles(...)`, `@Permissions(...)`, `@CheckPolicies(...)`, and `@Public()`. Protected routes automatically register OpenAPI `securitySchemes` (`BearerAuth` / `ApiKeyAuth`) in `/docs`.

### Validation, DTO Mapped Types & Exception Handling

- **`BaseDTO`** (strict camelCase JSON), **`RequestDTO`** (ergonomic `UUID`/`datetime`/`Enum` coercion), **`ResponseDTO`** (ignores extra ORM columns), plus 1-line mapped types: `UpdateUserDTO = PartialDTO(CreateUserDTO)`, `PickDTO(...)`, and `OmitDTO(...)`.
- Built-in `HttpException` hierarchy (`400`, `401`, `403`, `404`, `409`, `413`, `422`, `429`, `500`, `503`, `504`) and `@Catch(...)` `ExceptionFilter`s that also intercept FastAPI `422 RequestValidationError`s globally.

### Signals, Singleflight Caching, Real-Time, Queues & Admin Studio

- **Signals:** `EventEmitterModule.for_root()` + `@OnEvent(UserCreatedEvent, after_commit=True, async_background=True)`
- **Caching & Idempotency:** `CacheModule.for_root()` + `@Cacheable(ttl=60, tags=("users",))` (with Singleflight stampede protection), `@CacheEvict(...)`, and `@Idempotent()`
- **Rate Limiting:** `ThrottlerModule.for_root(limit=100, window=60)` + `@Throttle(...)` / `@SkipThrottle()`
- **Real-Time:** `@WebSocketGateway("/ws/chat")` + `@SubscribeMessage(...)` + `WebSocketRoomManager`, and `@Sse("/ai/stream")`
- **Scheduling & Queues:** `ScheduleModule.for_root()` (`@Cron`, `@Interval`, `@TimeoutTask`) and `QueueModule.for_root()` (`@Processor`, `@Process`)
- **Admin Studio & Health:** `AdminModule.for_root("/admin", resources=[...])` and `TerminusModule.for_root()` (`/health/live`, `/health/ready`)

---

## Testing

Use NestJS-style isolated module testing with provider and guard overrides:

```python
from nestapi_framework import Test


async def test_checkout_with_mock_gateway() -> None:
    module_ref = await (
        Test.create_testing_module(imports=[CheckoutApp])
        .override_provider(PaymentGateway)
        .use_value(FakePaymentGateway())
        .override_guard(JwtAuthGuard)
        .use_value(AllowAllGuard())
        .compile()
    )
    with module_ref.create_client() as client:
        assert client.get("/checkout/status").status_code == 200
```

---

## Production Deployment

1. Install optional performance & database extras:
   ```bash
   pip install "nestapi-framework[prisma,jwt,fast]"
   ```
2. Generate the Prisma client and apply migrations:
   ```bash
   prisma generate
   prisma migrate deploy
   ```
3. Enable `fast_json=True` (`ORJSONResponse`) and mount `TerminusModule.for_root()` for Kubernetes liveness/readiness probes.
4. Run behind Uvicorn workers:
   ```bash
   uvicorn main:fastapi_app --app-dir src --host 0.0.0.0 --port 8000 --workers 4 --proxy-headers
   ```

> **Multi-worker note:** In-memory defaults (`InMemoryCacheBackend`, `InMemoryQueueBackend`, `ThrottlerService`, `WebSocketRoomManager`) are process-local. For multi-worker horizontal scaling, plug in a shared Redis/database backend implementing the framework's `CacheBackend` / `QueueBackend` protocols (official Redis adapters are planned for `v3.1`).

---

## Documentation & Community

- **Official Documentation:** [https://nestapi-org.github.io/](https://nestapi-org.github.io/)
- **PyPI Package:** [https://pypi.org/project/nestapi-framework/](https://pypi.org/project/nestapi-framework/)
- **Source Code & Issues:** [https://github.com/shakib5560/NestAPI](https://github.com/shakib5560/NestAPI)
- **License:** [MIT](https://github.com/shakib5560/NestAPI/blob/main/LICENSE)
