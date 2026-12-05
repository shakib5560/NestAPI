# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
