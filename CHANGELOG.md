# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.0.1] - 2026-12-11

### Fixed

- Use absolute GitHub raw/blob URLs in `README.md` so the NestAPI logo, license, and changelog links render properly on PyPI.

## [3.0.0] - 2026-12-11

### Added

- **Boot-Time AOT DI Compiler & Tier-0 Zero-Overhead Routing** — `CompiledInjectionPlan` resolves
  constructor signatures and `typing.get_type_hints` once at boot; singleton controllers and AOP
  hooks are cached at startup; plain routes execute via a zero-allocation Tier-0 fast path.
- **`O(V + E)` Reverse-DAG Scope Coloring** — prevents captive dependencies (`SINGLETON` capturing
  `Scope.REQUEST`) via automatic NestJS-style scope bubbling or `strict_scopes=True` boot errors.
- **Pure-ASGI Radix-Trie Middleware Engine** — replaces Starlette `BaseHTTPMiddleware` with a
  single-task pure-ASGI engine supporting `PureASGIMiddleware`, `.exclude()`, HTTP method filtering,
  SSE streaming safety, and unified `RequestContext` `request_cache` sharing.
- **Advanced IoC Primitives** — `async def` `FactoryProvider`, `Annotated[T, Inject(token)]`,
  `Annotated[list[T], InjectAll(token)]` (`multi=True`), `ExistingProvider`, `DynamicModule`,
  `for_root_async`, safe `Optional[T]` fallback, and automatic `<locals>` PEP 563 resolution.
- **Super-Powered Prisma Suite** — `PrismaClientProxy`, `DevFallbackPrismaClient` (`dev_fallback`),
  container-resolved `@Transactional(propagation=REQUIRED | NESTED | REQUIRES_NEW)` with SQL
  `SAVEPOINT`s and `RequestContext.on_transaction_commit()`, `BaseRepository` soft-delete &
  multi-tenant scoping, `PrismaFilterSet` + `OffsetPageQuery` + `paginate()`, and `PrismaFactory`.
- **Hardened Auth & Parameter Decorators** — JWT `typ` (`access`/`refresh`) confusion protection,
  `jti` revocation & refresh rotation, `PasswordService` (`scrypt`), `RolesGuard`,
  `PermissionsGuard`, `PoliciesGuard`, automatic Swagger/OpenAPI `SecurityScheme` wiring, and
  `CurrentUser`, `CurrentUserAs`, `CurrentTenant`, `RequestId`, `ClientIp`, `create_param_decorator`.
- **DTO Mapped Types & Typed Config** — `RequestDTO`, `ResponseDTO`, `PartialDTO`, `PickDTO`,
  `OmitDTO`, upgraded `.env` parser (multiline, comments, `${VAR}` interpolation), and
  `ConfigModule.for_root(schema=AppSettings)`.
- **Domain Signals, Singleflight Caching, Throttling & Idempotency** — `EventEmitterModule` /
  `@OnEvent` (`priority`, `after_commit`, `async_background`), `CacheModule` / `@Cacheable` /
  `@CacheEvict` with Singleflight coalescing, `@Idempotent`, and `ThrottlerModule` / `@Throttle`.
- **Real-Time, Queues, Cron & Enterprise Modules** — `@WebSocketGateway` / `@SubscribeMessage` /
  `WebSocketRoomManager`, `@Sse` streaming, `ScheduleModule` (`@Cron`, `@Interval`, `@TimeoutTask`),
  `QueueModule` (`@Processor`, `@Process`, retries, dead-letters), `TerminusModule` health checks,
  `StorageModule`, API versioning (`@Controller(..., version=...)`), `fast_json`, and
  `Test.create_testing_module()`.
- **Auto-Generated Admin Studio & Supercharged CLI** — `AdminModule.for_root("/admin")` with
  `@AdminResource` & embedded SPA UI, `@Command` / `nestapi run`, `nestapi shell`, `nestapi routes`,
  `nestapi doctor`, `nestapi db seed`, bidirectional `nestapi g resource --fields` Prisma sync,
  `nestapi g from-schema`, and unified `PrismaService`-based `nestapi new` templates.

## [0.2.0] - 2026-12-06

### Added

- **`@Global()` module decorator** — marks a module's exports as application-wide, eliminating
  repetitive `imports` declarations across feature modules. Works in both stacking orders
  relative to `@Module()`. Private providers (absent from `exports`) are never leaked.
  `is_global_module(cls) -> bool` helper exposed publicly.
- **`PrismaModule.for_root(is_global=True)`** — `is_global` parameter (default `True`) makes
  the Prisma dynamic module global by default; `PrismaService` is now injectable everywhere
  without per-module imports.
- **`ConfigModule` / `ConfigService`** — environment-variable configuration system.
  `ConfigService` provides `get`, `get_int`, `get_bool`, `get_required`, `is_production`,
  and `is_development`. `ConfigModule.for_root(env_file, is_global=True)` returns a global
  dynamic module. Manual `.env` parser with no extra dependencies.
- **`JwtModule` / `JwtService` / `JwtAuthGuard`** — optional JWT authentication infrastructure.
  `JwtService` provides `create_access_token`, `create_refresh_token`, and `decode_token`.
  `JwtAuthGuard` extracts Bearer tokens and stores decoded payloads in `request.state.user`.
  All methods raise `NestAPIException("PyJWT is not installed")` if `PyJWT` is absent.
  `JwtModule.for_root(secret, ..., is_global=False)` for opt-in JWT wiring.
- **Full CLI rewrite** — Rich-powered terminal interface:
  - `nestapi --version` / `nestapi --help`
  - `nestapi new <project-name> [--dir] [--db sqlite|postgres|mysql] [--skip-install]` —
    interactive database prompt on TTY; sqlite default in CI. Generates 29 files.
  - `nestapi generate module|controller|service|guard|middleware|interceptor|pipe <name>`
  - `nestapi dev [--host] [--port] [--reload]` — Uvicorn dev server with startup banner
  - `nestapi build` — `python -m build` with helpful error if `build` not installed
  - `nestapi db generate|migrate|push|studio` — Prisma CLI wrappers with install guidance
- **Full project scaffolding** (`nestapi new`) generates a complete, runnable backend:
  `app/`, `prisma/schema.prisma`, `tests/`, `.env`, `.env.example`, `.gitignore`,
  `pyproject.toml`, `README.md`. Generated code is real and immediately importable.
- **`rich>=13.0.0`** added to core runtime dependencies (was dev-only).
- **Optional dependency groups**: `jwt = ["PyJWT>=2.8.0"]`, `config = []`.
- **77 new tests** across `test_config_module.py`, `test_jwt_module.py`,
  `test_cli_generators.py`, `test_new_project.py`. Total test count: 114.

### Changed

- `__version__` bumped to `0.2.0`.
- `pyproject.toml`: updated description, added Python 3.13 classifier.

## [0.1.0] - 2026-12-05

### Added
- Initial public release of **NestAPI** (`nestapi-framework` on PyPI, `nestapi_framework` import package).
- **Modular Architecture (`@Module`)**: Full module graph resolution, provider encapsulation, re-exports, and circular module dependency detection.
- **IoC Dependency Injection Container (`@Injectable`)**: Type-hint-driven constructor injection supporting `Scope.SINGLETON`, `Scope.REQUEST`, and `Scope.TRANSIENT`, plus `ClassProvider`, `ValueProvider`, `FactoryProvider`, and ABC/interface binding.
- **Class-Based Controllers & Routing (`@Controller`)**: `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete` decorators preserving full FastAPI parameter injection and OpenAPI/Swagger schema generation.
- **Request Lifecycle & AOP Primitives**:
  - Guards (`@UseGuards`, `CanActivate`)
  - Interceptors (`@UseInterceptors`, `Interceptor`, `CallHandler`)
  - Exception Filters (`@Catch`, `@UseFilters`, `ExceptionFilter`)
  - Class-based Middlewares (`NestMiddleware`, `MiddlewareConsumer`, `configure()`)
- **Application Factory**: `AppFactory.create(AppModule)` returning `Application` with `get_fastapi_instance()` and `run()`.
- **CLI Scaffolding**: `nestapi new`, `nestapi g module`, `nestapi g controller`, and `nestapi g service`.
- **Example Application**: Full Task Manager CRUD API in `examples/task_manager`.
