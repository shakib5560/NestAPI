# NestAPI Framework — Project Context

## What This Project Is

`nestapi-framework` is a published Python package (v0.1.0, MIT, PyPI) that layers NestJS-style enterprise architecture on top of FastAPI. It provides a full IoC DI container, modular encapsulation, class-based AOP lifecycle, Prisma ORM integration, N+1 query prevention, and strict type safety — all without replacing FastAPI's routing, OpenAPI schema generation, or Pydantic v2 validation.

**Stack:** Python 3.11+, FastAPI ≥ 0.110, Pydantic v2, Starlette, Uvicorn, Typer, AnyIO, Prisma (optional extra), Ruff, MyPy strict, pytest-asyncio.

**Package name:** `nestapi-framework` (import as `nestapi_framework`).  
**Version:** `0.2.0`  
**Source root:** `src/nestapi_framework/` (src-layout, PEP 517 Hatchling build).  
**Tests:** `tests/` with `asyncio_mode = "auto"` and `pythonpath = ["src", "."]` — 114 tests.  
**Examples:** `examples/task_manager/`.  
**Docs site:** `docs-site/` (Astro static site, pre-built in `docs-site/dist/`).

---

## Directory Map

```
src/nestapi_framework/
├── __init__.py              # Public API — re-exports every public symbol
├── py.typed                 # PEP 561 marker
├── auth/
│   ├── __init__.py          # Exports: JwtAuthGuard, JwtModule, JwtService
│   └── jwt.py               # JwtService, JwtAuthGuard, JwtModule.for_root()
├── cli/
│   └── main.py              # Rich/Typer CLI: new, generate (7 types), dev, build, db (4)
├── common/
│   ├── enums.py             # HttpMethod, Scope (SINGLETON | REQUEST | TRANSIENT)
│   ├── exceptions.py        # NestAPIException hierarchy + all HttpException subclasses
│   ├── interfaces.py        # ExecutionContext, CanActivate, Interceptor, CallHandler,
│   │                        # ExceptionFilter, NestMiddleware, MiddlewareConsumer,
│   │                        # ClassProvider, ValueProvider, FactoryProvider, Provider
│   └── lifecycle.py         # OnModuleInit, OnApplicationBootstrap, OnModuleDestroy,
│                            # BeforeApplicationShutdown, OnApplicationShutdown
├── concurrency/
│   ├── context.py           # RequestContext (contextvars), RequestContextMiddleware (pure ASGI),
│   │                        # RequestContextData, QueryMetric, QueryMetrics
│   ├── decorators.py        # @Timeout, @Retry, @RunInThreadPool
│   └── task_runner.py       # AsyncTaskRunner (asyncio.TaskGroup wrapper)
├── config/
│   ├── __init__.py          # Exports: ConfigModule, ConfigService, JwtConfig
│   └── settings.py          # ConfigService, ConfigModule.for_root(), JwtConfig dataclass
├── core/
│   ├── container.py         # DIContainer — resolve(), instantiate_class(), _resolve_binding()
│   ├── module_loader.py     # ModuleLoader, ModuleRef, ProviderBinding — topological load + cycle detection
│   ├── router_adapter.py    # RouterAdapter — converts @Controller classes → FastAPI APIRouter
│   └── application.py      # Application, AppFactory.create() — wires everything together
├── database/
│   ├── dataloader.py        # BaseDataLoader[TKey, TValue] — tick-coalesced batch loading
│   ├── pagination.py        # CursorPageQuery, PaginatedResponse[T]
│   ├── profiler.py          # QueryProfilerInterceptor
│   ├── repository.py        # BaseRepository[TModel, TCreateDTO, TUpdateDTO]
│   └── prisma/
│       ├── module.py        # PrismaModule.for_root(datasource_url, log_queries, client_factory, is_global=True)
│       ├── service.py       # PrismaService (singleton, OnModuleInit + OnApplicationShutdown)
│       └── transactional.py # @Transactional() — contextvars-propagated Prisma interactive tx
├── decorators/
│   ├── controller.py        # @Controller(prefix, tags)
│   ├── injectable.py        # @Injectable(scope=Scope.SINGLETON)
│   ├── lifecycle.py         # @UseGuards, @UseInterceptors, @UseFilters, @Catch — metadata helpers
│   ├── module.py            # @Module, @Global(), is_global_module(), GLOBAL_MODULE_METADATA_KEY
│   └── routes.py            # @Get, @Post, @Put, @Patch, @Delete + RouteMetadata
└── typing/
    ├── dto.py               # BaseDTO, ImmutableDTO, to_camel
    └── responses.py         # ApiResponse[T], ErrorResponse
```

---

## Core Architecture

### Boot sequence (`AppFactory.create`)

1. `ModuleLoader.load(root_module)` performs DFS, detects circular module imports, calls `configure(consumer)` for `NestModule` subclasses, and returns modules in topological (dependency-first) order.
2. A `DIContainer` is instantiated. Provider bindings are recorded in each `ModuleRef` during loading; the container resolves lazily on first access.
3. A FastAPI `lifespan` context manager runs `OnModuleInit`, `OnApplicationBootstrap`, and reverse-order shutdown hooks across all singleton instances.
4. `RouterAdapter.build_router` iterates every `@Controller` in every module, wraps each handler in a closure that runs the full guard → interceptor → handler → filter pipeline, and re-synthesises the method's `__signature__` so FastAPI can still inspect parameters for OpenAPI.
5. Class-based `NestMiddleware` registered via `MiddlewareConsumer` are mounted as `BaseHTTPMiddleware` with path-prefix filtering.
6. `RequestContextMiddleware` (pure ASGI, outermost) initialises `RequestContext` for every HTTP request and echoes `X-Request-ID`.

### Dependency Injection

- **Tokens** are Python types (classes, ABCs, or any hashable). `ClassProvider`, `ValueProvider`, and `FactoryProvider` map a token to a concrete implementation.
- **Scopes:** `SINGLETON` — one instance per container lifetime; `REQUEST` — one instance per HTTP request (stored in `request_cache` dict keyed by `ProviderBinding`); `TRANSIENT` — new instance every resolution.
- **Visibility:** a module only sees its own providers plus the `exports` of imported modules. Encapsulation is enforced; there is no global flat registry.
- **Resolution:** `DIContainer.resolve(token, module_ref)` → `_resolve_binding` → optional `_instantiate_provider_class`. Constructor parameters are discovered via `inspect.signature` + `get_type_hints`. `Optional[T]` is unwrapped to `T`. `Any`, unresolvable, or missing-with-default params are skipped.
- **Circular detection:** `resolving_stack` tuple passed down the call chain; raises `CircularDependencyException` with the full cycle path.

### Request Lifecycle Pipeline (per route)

```
Guards (global → controller → method)
  └─ can_activate(ExecutionContext) → bool  [raises ForbiddenException if False]
Interceptors (global → controller → method, reversed for wrapping)
  └─ intercept(ExecutionContext, CallHandler) → Any
      └─ CallHandler.handle() → controller method invocation
Exception Filters (method → controller → global)
  └─ catch(exc, ExecutionContext) → Response | body  [matched by @Catch types]
```

`ExecutionContext` carries `request`, `handler`, `controller_cls`, and `kwargs` (FastAPI path/query/body params).

### Module Re-exports and Encapsulation

Modules export individual provider tokens or entire imported modules. Re-exporting a module makes all of that module's exports available to any module that imports the re-exporter. The `ModuleLoader` validates all exports at load time and raises `ProviderNotFoundException` for any token not in `visible_providers`.

---

## Key Contracts and Invariants

| Component | Invariant |
|---|---|
| `@Module` | Every class in `controllers`, `providers`, `imports`, `exports` must be a type decorated with the matching decorator, or a `Provider` variant. |
| `@Injectable` | Declares scope metadata only. No class must be instantiated outside the DI container for framework-managed code paths. |
| `@Controller` | Must declare a `prefix` string. Each method decorated with an HTTP verb decorator becomes one FastAPI route. |
| `BaseDTO` | `strict=True`, `extra="forbid"`, camelCase alias generator, `str_strip_whitespace=True`. JSON input uses camelCase keys; Python code uses snake_case attributes. |
| `PrismaService.active_client` | Returns the transaction client from `RequestContext` if `@Transactional()` is active, otherwise the root Prisma client. All `BaseRepository` operations go through `active_client`. |
| `BaseDataLoader` | Must be `Scope.REQUEST`. Batches all `load()` calls within a single event-loop tick into one `batch_load_fn` call. Returns a sequence aligned with keys or a mapping. |
| `RequestContextMiddleware` | Pure ASGI (not Starlette `BaseHTTPMiddleware`). It is added last via `fastapi_app.add_middleware` so it wraps the entire stack as the outermost middleware. |

---

## Exception Hierarchy

```
Exception
└── NestAPIException               # framework-level errors
    ├── CircularDependencyException
    ├── ProviderNotFoundException
    └── NPlusOneDetectedException
└── HttpException                  # mapped to JSON by global exception handler
    ├── BadRequestException         (400)
    ├── UnauthorizedException       (401)
    ├── ForbiddenException          (403)
    ├── NotFoundException           (404)
    ├── ConflictException           (409)
    ├── UnprocessableEntityException (422)
    ├── InternalServerErrorException (500)
    └── GatewayTimeoutException     (504)
```

`HttpException.to_dict()` returns `{"statusCode": ..., "message": ...}` or merges a dict `detail`.

---

## Provider Scopes Cheat-Sheet

```python
# Singleton — created once, shared across all requests
@Injectable(scope=Scope.SINGLETON)   # default if omitted

# Request — created once per HTTP request, shared within that request
@Injectable(scope=Scope.REQUEST)

# Transient — new instance every time it is resolved
@Injectable(scope=Scope.TRANSIENT)

# Abstract binding
ClassProvider(provide=AbstractRepo, use_class=ConcreteRepo)

# Static value
ValueProvider(provide=ConfigDict, use_value={"env": "prod"})

# Factory with injected deps
FactoryProvider(provide=DbClient, use_factory=lambda cfg: DbClient(cfg["dsn"]), inject=[ConfigDict])
```

---

## Concurrency Primitives

| Symbol | Description |
|---|---|
| `RequestContext` | Static methods over a `ContextVar[RequestContextData]`. Thread/task-safe. Carries `request_id`, `user`, `db_transaction`, `query_metrics`. |
| `RequestContextMiddleware` | Pure ASGI. Sets `X-Request-ID` on responses. |
| `AsyncTaskRunner` | Thin wrapper around `asyncio.TaskGroup` for structured concurrent tasks within a request. |
| `@Timeout(seconds)` | Wraps an async method; raises `GatewayTimeoutException` on `asyncio.timeout` expiry. |
| `@Retry(max_attempts, backoff, exceptions)` | Exponential backoff retry decorator for async methods. |
| `@RunInThreadPool` | Offloads sync/CPU-bound functions to AnyIO's thread pool. |

---

## Prisma Integration

```python
# 1. Import PrismaModule in root or feature module
@Module(imports=[PrismaModule.for_root(log_queries=True)])

# 2. PrismaService is auto-available in any module that imports PrismaModule
#    It connects on OnModuleInit, disconnects on OnApplicationShutdown.

# 3. Use BaseRepository for CRUD
class UserRepository(BaseRepository[User, CreateUserDTO, UpdateUserDTO]):
    def __init__(self, prisma: PrismaService) -> None:
        super().__init__(prisma, "user")   # "user" = prisma.user delegate name

# 4. @Transactional() propagates the tx client via RequestContext
@Transactional()
async def transfer(self, ...):
    # prisma.active_client is now the tx client for all nested repo calls
    # Re-entrant: nested @Transactional() methods participate in the outer tx
```

`PrismaModule.for_root(datasource_url, log_queries, client_factory)` returns a dynamic `@Module` class that provides `PrismaConfig` and `PrismaService` and exports both.

---

## DTO Conventions

- Input DTOs extend `BaseDTO` (mutable, strict, camelCase JSON).
- Read/value DTOs extend `ImmutableDTO` (frozen=True, same config).
- Always use `model_validate(data)` not `__init__` directly for untrusted input.
- `by_alias=True` required when calling `model_dump()` for JSON output.
- Field names are snake_case in Python; camelCase over the wire automatically via `alias_generator=to_camel`.

---

## Testing Patterns

- Use `httpx.TestClient(app.get_fastapi_instance())` or `httpx.AsyncClient(app=fastapi_app)`.
- `AppFactory.create(SomeModule)` in test scope to get an isolated app instance.
- Reset class-level counters before tests that check singleton/request/transient behaviour.
- `pytest.raises(CircularDependencyException)` and `pytest.raises(ProviderNotFoundException)` for DI error cases.
- Tests use `asyncio_mode = "auto"` — no need to decorate with `@pytest.mark.asyncio`.
- Prisma tests mock `PrismaService` via `ValueProvider` or `client_factory` to avoid a live DB.

---

## Code Quality

- **Ruff:** `line-length = 100`, selects E/W/F/I/B/UP/SIM, ignores B008 (FastAPI `Depends` default).
- **MyPy:** `--strict`, `warn_return_any`, source under `src/nestapi_framework`.
- **Formatting:** Ruff format (Black-compatible).
- Run before committing: `ruff check .`, `ruff format --check .`, `mypy src`, `pytest -v`.

---

## Public API Surface (`__all__` in `__init__.py`)

All symbols are importable directly from `nestapi_framework`. The full list includes every decorator, provider type, exception, interface, lifecycle protocol, concurrency primitive, database helper, DTO base, and response type. Never import from internal sub-modules in application code — always import from `nestapi_framework` directly.

---

## CLI

```bash
nestapi --version
nestapi new <project-name> [--dir PATH] [--db sqlite|postgres|mysql] [--skip-install]
nestapi generate module|controller|service|guard|middleware|interceptor|pipe <name> [--path PATH]
nestapi g <...>                        # alias for generate
nestapi dev [--host TEXT] [--port INT] [--reload/--no-reload]
nestapi build
nestapi db generate|migrate|push|studio
```

Both `nestapi` and `nestapi-framework` entry points map to `nestapi_framework.cli.main:app`.

`nestapi new` is interactive on TTY (asks DB provider 1=PostgreSQL 2=MySQL 3=SQLite). In CI or when `--db` is passed, it defaults to that value without prompting. It generates 29 files including working app code, tests, prisma schema, `.env`, and `.gitignore`.

`nestapi db *` commands require the `prisma` CLI. If absent, the commands print a styled error panel with `pip install "nestapi-framework[prisma]"` instructions.

`nestapi dev` runs `uvicorn main:fastapi_app --reload` from the cwd and prints a Rich startup banner.

## Config Module

```python
# Global by default — import once in AppModule, available everywhere
from nestapi_framework import ConfigModule, ConfigService

config_module = ConfigModule.for_root(env_file=".env", is_global=True)

# In any service:
class AppService:
    def __init__(self, config: ConfigService) -> None:
        self._debug = config.get_bool("APP_DEBUG", default=False)
        self._db_url = config.get_required("DATABASE_URL")
```

`ConfigService` reads from `os.environ` after loading the `.env` file on init. No `python-dotenv` dependency — the parser is 25 lines of stdlib code. `get_required` raises `NestAPIException` with the missing key name.

## JWT Module

```python
from nestapi_framework import JwtModule, JwtAuthGuard, UseGuards

@Module(imports=[JwtModule.for_root(secret="my-secret", is_global=False)])
class AuthModule: pass

# Protect a route:
@Get("/profile")
@UseGuards(JwtAuthGuard)
async def profile(self, request: Request) -> dict:
    return {"user": request.state.user}
```

`JwtService` and `JwtAuthGuard` require `PyJWT` at runtime (`pip install "nestapi-framework[jwt]"`). All token methods raise `NestAPIException("PyJWT is not installed. Run: pip install PyJWT")` with a clear message if the package is absent. `JwtModule.for_root` defaults to `is_global=False` — opt-in.
