<div align="center">

<img src="https://raw.githubusercontent.com/shakib5560/NestAPI/main/nestapi.svg" alt="NestAPI Logo" width="96" height="71" />

# NestAPI

### Django-inspired Apps. NestJS-inspired Architecture. FastAPI-powered Backend Development.

NestAPI is a structured Python backend framework built on **FastAPI**, **Pydantic v2**, and **Starlette**, designed to help developers build modular, maintainable backend applications with a Django-inspired app organization and NestJS-inspired development architecture.

[![PyPI](https://img.shields.io/pypi/v/nestapi-framework?style=flat-square&color=10B981&label=PyPI)](https://pypi.org/project/nestapi-framework/)
[![Downloads](https://img.shields.io/pypi/dm/nestapi-framework?style=flat-square&color=059669&label=Downloads)](https://pypi.org/project/nestapi-framework/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Typing: PEP 561](https://img.shields.io/badge/typing-PEP%20561%20(py.typed)-3178C6?style=flat-square)](https://github.com/shakib5560/NestAPI/blob/main/src/nestapi_framework/py.typed)
[![Docs](https://img.shields.io/badge/docs-nestapi--org.github.io-F0144A?style=flat-square)](https://nestapi-org.github.io/)
[![License: MIT](https://img.shields.io/badge/license-MIT-111827?style=flat-square)](https://github.com/shakib5560/NestAPI/blob/main/LICENSE)

[Documentation](https://nestapi-org.github.io/) · [PyPI](https://pypi.org/project/nestapi-framework/) · [Quick Start](#quick-start) · [CLI Reference](#cli-reference) · [Benchmarks](#performance--benchmarks) · [API Reference](#api-reference)

</div>

---

## Table of Contents

- [What is NestAPI?](#what-is-nestapi)
- [Why NestAPI?](#why-nestapi)
- [Architectural Philosophy](#architectural-philosophy)
- [Core Features](#core-features)
- [Architecture Overview](#architecture-overview)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [CLI Reference](#cli-reference)
- [Building Applications with Apps](#building-applications-with-apps)
- [Services and Dependency Injection](#services-and-dependency-injection)
- [Request Lifecycle and Common Components](#request-lifecycle-and-common-components)
- [CRUD Resource Generation](#crud-resource-generation)
- [Database & Prisma](#database--prisma)
- [Examples](#examples)
- [Type Safety](#type-safety)
- [Performance & Benchmarks](#performance--benchmarks)
- [Official Documentation](#official-documentation)
- [API Reference](#api-reference)
- [Technology Stack](#technology-stack)
- [Contributing](#contributing)
- [License](#license)

---

## What is NestAPI?

NestAPI (`nestapi-framework`) gives FastAPI backends a clear, repeatable structure from day one. Instead of leaving every team to invent its own folder layout, dependency wiring, and cross-cutting conventions, NestAPI provides:

- **Django-inspired application organization** via `src/apps/<domain>/` and `@App(...)`.
- **NestJS-inspired backend architecture** with IoC Dependency Injection, `@Module`, `@Controller`, `@Injectable`, Guards, Middleware, Interceptors, Pipes, and Exception Filters.
- **FastAPI-powered API development** with native `async`/`await`, Pydantic v2 validation, and automatic OpenAPI / Swagger UI (`/docs`).
- **A CLI-assisted workflow** (`nestapi new`, `nestapi g app`, `nestapi g service`, `nestapi g resource --crud`, `nestapi dev`, `nestapi db`) that scaffolds working code rather than empty placeholders.

---

## Why NestAPI?

FastAPI excels at routing, validation, and async performance, but larger API codebases often run into structural friction as they grow:

- **Unstructured growth**: Routes, schemas, database calls, and business logic accumulate in flat files or ad-hoc folders.
- **Repeated boilerplate**: Every new domain requires wiring routers, DTOs, services, and tests by hand.
- **Poor domain separation**: Unrelated features import each other's internals directly, making refactoring risky.
- **Scattered cross-cutting logic**: Auth checks, logging, timing, and error formatting end up duplicated across endpoints.
- **Inconsistent project organization**: Each service or repository adopts a different layout.

NestAPI addresses these problems by separating **business domains** (`src/apps/`), **reusable cross-cutting components** (`src/common/`), **configuration** (`src/config/`), and **database lifecycle management** (`src/database/`), while coordinating them through a lightweight IoC container and CLI.

---

## Architectural Philosophy

NestAPI draws architectural inspiration from three ecosystems without claiming complete feature parity with Django or NestJS:

- **Django-inspired Apps** — Business domains such as `users`, `products`, `orders`, and `payments` live as self-contained applications under `src/apps/`. Each app owns its `@App` registration, controller, service, DTOs, entities, and tests.
- **NestJS-inspired Architecture** — Constructor-based Dependency Injection, `@App` / `@Module` encapsulation, `@Global()` shared providers, and class-based AOP primitives (`CanActivate` guards, `NestMiddleware`, `Interceptor`, `PipeTransform`, and `ExceptionFilter`).
- **FastAPI Foundation** — Built directly on FastAPI, Starlette, and Pydantic v2 so you retain native ASGI performance, FastAPI parameter injection, and OpenAPI 3.1 schema generation.

---

## Core Features

- **Modular App Architecture (`@App`, `NestAPI`)**: Register domain apps via `app.register_apps([...])` with automatic route mounting, DI wiring, duplicate registration protection, and optional `discover_apps()`.
- **Encapsulated Modules (`@Module`, `@Global`)**: Explicit `imports`, `controllers`, `providers`, and `exports` with circular dependency detection and global provider broadcasting.
- **IoC Dependency Injection (`@Injectable`)**: Type-hint-driven constructor injection supporting `Scope.SINGLETON`, `Scope.REQUEST`, `Scope.TRANSIENT`, `ClassProvider`, `ValueProvider`, and `FactoryProvider`.
- **Controllers & Services (`@Controller`)**: `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete` with business logic isolated in `@Injectable()` services.
- **Guards & Middleware**: `@UseGuards` (`CanActivate`), `@Public()`, `@Roles()`, `@SetMetadata()`, and class-based `NestMiddleware` via `register_middleware()` or `NestModule.configure()`.
- **Interceptors, Pipes & Exception Filters**: `@UseInterceptors` (`Interceptor`), `@UsePipes` (`PipeTransform`), and `@UseFilters` + `@Catch` (`ExceptionFilter`).
- **CLI Scaffolding & CRUD Generation**: `nestapi new`, `nestapi g app`, `nestapi g service`, `nestapi g resource --crud`, and `nestapi dev`.
- **Configuration Management**: `ConfigModule.for_root()` and `ConfigService` with `.env` loading.
- **Prisma Integration**: Centralized `DatabaseService` / `PrismaService` lifecycle management, `BaseRepository`, `@Transactional()`, and `nestapi db` CLI wrappers.
- **N+1 Prevention & Strict DTOs**: `BaseDataLoader`, `QueryProfilerInterceptor`, `CursorPageQuery`, `BaseDTO`, `ImmutableDTO`, `ApiResponse[T]`, and PEP 561 `py.typed`.
- **Structured Async Concurrency**: `RequestContext` (`contextvars`), `AsyncTaskRunner` (`asyncio.TaskGroup`), `@Timeout`, `@Retry`, `@RunInThreadPool`, and formal lifecycle hooks.

---

## Architecture Overview

Running `nestapi new my-project --db sqlite` scaffolds the following verified project layout:

```text
my-project/
├── src/
│   ├── __init__.py
│   ├── main.py                              # ASGI entrypoint (exposes fastapi_app)
│   ├── app.py                               # NestAPI app registration & global AOP
│   │
│   ├── apps/                                # Django-inspired business-domain apps
│   │   ├── __init__.py
│   │   └── users/
│   │       ├── __init__.py
│   │       ├── app.py                       # @App(name="users", ...)
│   │       ├── controller.py                # CRUD HTTP endpoints
│   │       ├── service.py                   # Business logic & DB orchestration
│   │       ├── dto/
│   │       │   ├── __init__.py
│   │       │   ├── create_user.py           # Pydantic create DTO
│   │       │   └── update_user.py           # Pydantic update DTO
│   │       ├── entities/
│   │       │   ├── __init__.py
│   │       │   └── user.py                  # Domain entity / response schema
│   │       └── tests/
│   │           ├── __init__.py
│   │           └── test_users.py            # App-level CRUD tests
│   │
│   ├── common/                              # NestJS-inspired cross-cutting layer
│   │   ├── __init__.py
│   │   ├── guards/                          # ApiKeyGuard, RolesGuard
│   │   ├── middleware/                      # RequestLoggerMiddleware (X-Request-ID)
│   │   ├── interceptors/                    # TimingInterceptor
│   │   ├── pipes/                           # StripWhitespacePipe
│   │   ├── filters/                         # HttpExceptionFilter
│   │   ├── decorators/                      # Public, Roles, SetMetadata
│   │   └── exceptions/                      # HttpException subclasses
│   │
│   ├── config/
│   │   ├── __init__.py
│   │   ├── environment.py                   # Typed Environment dataclass
│   │   └── settings.py                      # ConfigModule.for_root()
│   │
│   └── database/
│       ├── __init__.py
│       ├── database.py                      # @Global() DatabaseModule
│       ├── prisma_service.py                # Lifecycle-managed DatabaseService
│       └── prisma_client.py                 # Safe Prisma client factory
│
├── prisma/
│   └── schema.prisma                        # Prisma schema (sqlite|postgresql|mysql)
│
├── tests/
│   ├── __init__.py
│   └── test_app.py                          # Smoke & OpenAPI tests
│
├── .env                                     # Local environment variables
├── .env.example                             # Committed placeholder template
├── .gitignore
├── pyproject.toml                           # Dependencies & pytest pythonpath=["src", "."]
└── README.md
```

- `src/main.py` — ASGI entrypoint creating `fastapi_app` for Uvicorn.
- `src/app.py` — Configures `NestAPI`, imports shared modules, registers domain apps, and attaches global middleware, interceptors, and filters.
- `src/apps/` — Independent business-domain applications.
- `src/common/` — Reusable cross-cutting components shared across apps.
- `src/config/` — Environment loading and `ConfigModule` settings.
- `src/database/` — Centralized Prisma client factory and `DatabaseService` lifecycle.
- `prisma/` — Prisma schema and migrations directory.

---

## Installation

**Requirements:** Python `3.11+`

Package installation and project creation are separate steps. Install `nestapi-framework` in a virtual environment first (recommended to avoid PEP 668 externally-managed environment errors on modern Linux/macOS Python installations):

```bash
python3 -m venv .venv
source .venv/bin/activate

# Core framework
pip install nestapi-framework

# Optional: with Prisma ORM support
pip install "nestapi-framework[prisma]"
```

---

## Quick Start

Scaffold a project, run its generated test suite, and start the development server:

```bash
nestapi new my-project --db sqlite
cd my-project
pytest
nestapi dev
```

`nestapi dev` automatically detects `src/main.py` and starts Uvicorn (`uvicorn main:fastapi_app --app-dir src --reload`). Open `http://127.0.0.1:8000/docs` to explore the interactive Swagger UI.

---

## CLI Reference

Installing `nestapi-framework` registers both `nestapi` and `nestapi-framework`.

```bash
nestapi --help
```

| Command | Purpose | Example | Generated Output |
| :--- | :--- | :--- | :--- |
| `nestapi new` | Scaffold a new project | `nestapi new my-project --db sqlite` | Full `src/` project tree, `prisma/`, `tests/`, `.env`, `pyproject.toml` |
| `nestapi dev` | Run Uvicorn dev server | `nestapi dev --port 8000` | Starts `main:fastapi_app --app-dir src --reload` |
| `nestapi g app` | Generate a domain app | `nestapi g app orders` | `src/apps/orders/` (`app.py`, `controller.py`, `service.py`, `dto/`, `entities/`, `tests/`) + registers in `src/app.py` |
| `nestapi g resource` | Generate a resource app (CRUD by default) | `nestapi g resource products --crud` | `src/apps/products/` with full CRUD controller, service, DTOs, entity, tests + registers in `src/app.py` |
| `nestapi g service` | Generate an `@Injectable` service | `nestapi g service users/auth` | `src/apps/users/auth_service.py` (or `<name>_service.py` with `--path`) |
| `nestapi g controller` | Generate a `@Controller` | `nestapi g controller users/profile` | `src/apps/users/profile_controller.py` (or `<name>_controller.py` with `--path`) |
| `nestapi g module` | Generate a NestJS-style module | `nestapi g module legacy_orders` | `<name>/<name>_module.py`, `<name>_controller.py`, `<name>_service.py` |
| `nestapi g guard` | Generate a `CanActivate` guard | `nestapi g guard jwt_auth` | `src/common/guards/jwt_auth_guard.py` |
| `nestapi g middleware` | Generate a `NestMiddleware` | `nestapi g middleware correlation` | `src/common/middleware/correlation_middleware.py` |
| `nestapi g interceptor` | Generate an `Interceptor` | `nestapi g interceptor logging` | `src/common/interceptors/logging_interceptor.py` |
| `nestapi g pipe` | Generate a `PipeTransform` pipe | `nestapi g pipe trim` | `src/common/pipes/trim_pipe.py` |
| `nestapi g filter` | Generate an `ExceptionFilter` | `nestapi g filter http_error` | `src/common/filters/http_error_filter.py` |
| `nestapi db generate` | Run `prisma generate` | `nestapi db generate` | Generates the Python Prisma client |
| `nestapi db migrate` | Run `prisma migrate dev` | `nestapi db migrate` | Creates and applies Prisma migrations |
| `nestapi db push` | Run `prisma db push` | `nestapi db push` | Pushes `prisma/schema.prisma` to the database |
| `nestapi db studio` | Run `prisma studio` | `nestapi db studio` | Opens Prisma Studio |
| `nestapi build` | Build Python wheel & sdist | `nestapi build` | Outputs distributions via `python -m build` |

---

## Building Applications with Apps

Each business domain lives in `src/apps/<name>/` and declares an `@App` class in `app.py`:

```python
# src/apps/products/app.py
from nestapi_framework import App

from .controller import ProductsController
from .service import ProductsService


@App(
    name="products",
    tags=["Products"],
    controllers=[ProductsController],
    providers=[ProductsService],
    exports=[ProductsService],
)
class ProductsApp:
    pass
```

Register your domain apps centrally in `src/app.py`:

```python
# src/app.py
from nestapi_framework import NestAPI

from apps.orders.app import OrdersApp
from apps.products.app import ProductsApp
from apps.users.app import UsersApp
from common.filters.http_exception_filter import HttpExceptionFilter
from common.interceptors.timing_interceptor import TimingInterceptor
from common.middleware.request_logger import RequestLoggerMiddleware
from config.settings import config_module
from database.database import database_module


def create_app() -> NestAPI:
    app = NestAPI(
        title="Commerce API",
        version="0.1.0",
        imports=[config_module, database_module],
    )

    app.register_apps([
        UsersApp,
        ProductsApp,
        OrdersApp,
    ])

    app.register_middleware(RequestLoggerMiddleware, routes=["*"])
    app.use_global_interceptors(TimingInterceptor)
    app.use_global_filters(HttpExceptionFilter)
    return app
```

- **Automatic route & DI registration**: All controllers and providers declared on registered `@App` classes are mounted onto FastAPI and wired into the DI container.
- **Duplicate registration protection**: Registering the same app class twice or two apps with the same `name` raises `NestAPIException`.
- **Optional discovery**: `discover_apps("apps")` imports `apps.<name>.app` submodules in sorted order and returns all `@App`-decorated classes.

---

## Services and Dependency Injection

Services hold business logic outside HTTP controllers and are decorated with `@Injectable()`. Dependencies are resolved automatically from constructor type hints:

```python
from nestapi_framework import Controller, Get, Injectable, Scope


@Injectable(scope=Scope.SINGLETON)
class PricingService:
    def apply_discount(self, price: float, percent: float) -> float:
        return round(price * (1 - percent / 100), 2)


@Injectable()
class OrdersService:
    def __init__(self, pricing: PricingService) -> None:
        self._pricing = pricing

    async def quote(self, unit_price: float) -> dict[str, float]:
        return {"final_price": self._pricing.apply_discount(unit_price, 10)}


@Controller("/orders", tags=["Orders"])
class OrdersController:
    def __init__(self, orders: OrdersService) -> None:
        self._orders = orders

    @Get("/quote")
    async def get_quote(self, price: float = 100.0) -> dict[str, float]:
        return await self._orders.quote(price)
```

Services are not tied to HTTP controllers: resolve any registered provider programmatically for background tasks, scheduled jobs, or CLI scripts via `app.resolve(OrdersService)`.

### Provider Bindings (`ClassProvider`, `ValueProvider`, `FactoryProvider`)

```python
from abc import ABC, abstractmethod
from nestapi_framework import (
    ClassProvider,
    FactoryProvider,
    Injectable,
    Module,
    Scope,
    ValueProvider,
)


class Mailer(ABC):
    @abstractmethod
    def send(self, to: str, body: str) -> None: ...


@Injectable(scope=Scope.SINGLETON)
class SmtpMailer(Mailer):
    def send(self, to: str, body: str) -> None:
        print(f"Sending to {to}: {body}")


@Injectable(scope=Scope.REQUEST)
class RequestAuditService:
    pass


@Module(
    providers=[
        ClassProvider(provide=Mailer, use_class=SmtpMailer),
        ValueProvider(provide=dict, use_value={"env": "production"}),
        FactoryProvider(
            provide=str,
            use_factory=lambda cfg: f"env:{cfg['env']}",
            inject=[dict],
        ),
        RequestAuditService,
    ],
    exports=[Mailer],
)
class CoreModule:
    pass
```

### Global Modules (`@Global`)

Marking a module with `@Global()` makes its `exports` visible in every module and app in the application graph without repetitive imports. Private providers (absent from `exports`) remain encapsulated.

```python
from nestapi_framework import Global, Injectable, Module


@Injectable()
class ConfigService:
    def get(self, key: str) -> str:
        return f"{key}=value"


@Global()
@Module(providers=[ConfigService], exports=[ConfigService])
class CoreModule:
    pass


@Injectable()
class UserService:
    def __init__(self, config: ConfigService) -> None:
        self._config = config


@Module(providers=[UserService])
class UsersModule:
    pass


@Module(imports=[CoreModule, UsersModule])
class AppModule:
    pass
```

**Precedence** (highest to lowest): a module's own providers → explicitly imported module exports → global exports. If two `@Global()` modules export the same token, `AppFactory.create` raises `NestAPIException`.

---

## Request Lifecycle and Common Components

NestAPI executes requests in a deterministic pipeline derived from `RouterAdapter` and `AppFactory`:

```mermaid
flowchart TB
    Client["HTTP Request"] --> Rtx["RequestContextMiddleware (contextvars)"]
    Rtx --> MW["NestMiddleware (register_middleware / NestModule.configure)"]
    MW --> Guards["Guards (@UseGuards -> CanActivate)"]
    Guards --> IntPre["Interceptors Pre-Handler (@UseInterceptors)"]
    IntPre --> Pipes["Pipes (@UsePipes -> PipeTransform)"]
    Pipes --> Handler["Controller Method (@Controller)"]
    Handler --> IntPost["Interceptors Post-Handler"]
    IntPost --> Resp["FastAPI Response"]
    Guards -. "Exception" .-> Filters["Exception Filters (@Catch / @UseFilters)"]
    Pipes -. "Exception" .-> Filters
    Handler -. "Exception" .-> Filters
```

- **Middleware (`NestMiddleware`)**: ASGI request/response processing (request IDs, logging, headers).
- **Guards (`CanActivate`)**: Authorization and RBAC checks; pair with `@Public()` and `@Roles(...)` decorators.
- **Interceptors (`Interceptor`)**: Wrap handler execution around `await next_handler.handle()` for timing, logging, or response shaping.
- **Pipes (`PipeTransform`)**: Transform or validate controller method arguments before the handler runs (`@UsePipes(...)` or `app.use_global_pipes(...)`).
- **Exception Filters (`ExceptionFilter` + `@Catch`)**: Map raised exceptions to structured JSON error payloads (method → controller → global precedence).
- **Lifecycle Hooks**: `OnModuleInit`, `OnApplicationBootstrap`, `OnModuleDestroy`, `BeforeApplicationShutdown`, and `OnApplicationShutdown`.

```python
from fastapi.responses import JSONResponse
from nestapi_framework import (
    CanActivate,
    Catch,
    Controller,
    ExceptionFilter,
    ExecutionContext,
    Get,
    Injectable,
    Public,
    UnauthorizedException,
    UseFilters,
    UseGuards,
    is_public,
)


@Injectable()
class ApiKeyGuard(CanActivate):
    async def can_activate(self, context: ExecutionContext) -> bool:
        if is_public(context.get_handler()):
            return True
        if context.get_request().headers.get("X-API-Key") != "secret-key":
            raise UnauthorizedException("Missing or invalid X-API-Key")
        return True


@Catch(ValueError)
class ValueErrorFilter(ExceptionFilter):
    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        return JSONResponse(status_code=400, content={"message": str(exception)})


@Controller("/secure")
@UseGuards(ApiKeyGuard)
@UseFilters(ValueErrorFilter)
class SecureController:
    @Get("/health")
    @Public()
    async def health(self) -> dict[str, str]:
        return {"status": "ok"}

    @Get("/data")
    async def data(self) -> dict[str, str]:
        return {"status": "authorized"}
```

---

## CRUD Resource Generation

Generate a complete async CRUD domain app with one command:

```bash
nestapi g resource users --crud
```

Generated files under `src/apps/users/`:

```text
src/apps/users/
├── __init__.py
├── app.py                  # @App(name="users", ...)
├── controller.py           # HTTP endpoints + Query pagination
├── service.py              # Async CRUD business logic + DatabaseService
├── dto/
│   ├── __init__.py
│   ├── create_user.py      # CreateUserDto (Pydantic BaseModel)
│   └── update_user.py      # UpdateUserDto (optional fields)
├── entities/
│   ├── __init__.py
│   └── user.py             # User response/entity schema
└── tests/
    ├── __init__.py
    └── test_users.py       # End-to-end TestClient CRUD lifecycle test
```

Verified endpoints exposed by the generated controller:

| Method | Endpoint | Behavior |
| :--- | :--- | :--- |
| `POST` | `/users/` | Create a record (`201 Created`, Pydantic validation) |
| `GET` | `/users/` | List records with `skip` (`>= 0`) and `limit` (`1..100`) pagination |
| `GET` | `/users/{user_id}` | Fetch single record (`404 Not Found` via `NotFoundException` if missing) |
| `PATCH` | `/users/{user_id}` | Partial update (`404 Not Found` if missing) |
| `DELETE` | `/users/{user_id}` | Delete record (`404 Not Found` if missing) |

---

## Database & Prisma

Scaffolded projects centralize database setup in `src/database/` and `prisma/schema.prisma`:

- `src/config/environment.py` reads `DATABASE_URL` from `.env`.
- `src/database/prisma_client.py` safely instantiates the Python `Prisma` client and logs clear setup instructions if `nestapi-framework[prisma]` is not installed or `nestapi db generate` has not been run yet.
- `src/database/prisma_service.py` defines a singleton `DatabaseService` implementing `OnModuleInit` (`connect()`) and `OnApplicationShutdown` (`disconnect()`).
- `src/database/database.py` exports `@Global() DatabaseModule`, making `DatabaseService` injectable in any app without repetitive imports.
- Generated CRUD services inject `DatabaseService`, using the Prisma model delegate when connected and falling back to an async in-memory store so freshly scaffolded projects run immediately.

For explicit Prisma + Unit-of-Work repositories, the framework also provides `PrismaModule.for_root()`, `PrismaService`, `BaseRepository`, and `@Transactional()`:

```python
from nestapi_framework import (
    BaseRepository,
    Injectable,
    Module,
    PrismaModule,
    PrismaService,
    Transactional,
)


@Injectable()
class UserRepository(BaseRepository[User, CreateUserDTO, UpdateUserDTO]):
    def __init__(self, prisma: PrismaService) -> None:
        super().__init__(prisma, "user")


@Injectable()
class UserService:
    def __init__(self, prisma: PrismaService, repo: UserRepository) -> None:
        self._prisma = prisma
        self._repo = repo

    @Transactional()
    async def create_user(self, dto: CreateUserDTO) -> User:
        return await self._repo.create(dto)


# is_global=True (default): import PrismaModule once in your root module.
@Module(
    imports=[PrismaModule.for_root(log_queries=True)],
    providers=[UserRepository, UserService],
)
class UsersModule:
    pass
```

Setup workflow when using Prisma:

```bash
pip install "nestapi-framework[prisma]"
nestapi db generate
nestapi db push
```

---

## Examples

A single-file runnable `NestAPI` application using `@App`:

```python
from nestapi_framework import App, Controller, Get, Injectable, NestAPI


@Injectable()
class GreetingService:
    def greet(self, name: str) -> dict[str, str]:
        return {"message": f"Hello, {name}!"}


@Controller("/greetings", tags=["Greetings"])
class GreetingController:
    def __init__(self, service: GreetingService) -> None:
        self._service = service

    @Get("/{name}")
    async def say_hello(self, name: str) -> dict[str, str]:
        return self._service.greet(name)


@App(
    name="greetings",
    controllers=[GreetingController],
    providers=[GreetingService],
)
class GreetingsApp:
    pass


app = NestAPI(title="My NestAPI Service")
app.register_apps([GreetingsApp])
fastapi_app = app.get_fastapi_instance()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
```

For a complete multi-file example using `@Module` and `AppFactory`, see the [Task Manager Example](https://github.com/shakib5560/NestAPI/blob/main/examples/task_manager/main.py).

---

## Type Safety

`nestapi-framework` includes a PEP 561 `py.typed` marker and strict Pydantic v2 DTOs:

```python
from nestapi_framework import ApiResponse, BaseDTO, ImmutableDTO


class UserCreateDTO(BaseDTO):
    first_name: str
    age: int


class UserReadDTO(ImmutableDTO):  # frozen=True
    first_name: str
    age: int


# Strict mode, extra="forbid", whitespace stripping, and camelCase JSON aliasing
dto = UserCreateDTO.model_validate({"firstName": "  Ada  ", "age": 30})
assert dto.first_name == "Ada"
assert dto.model_dump(by_alias=True) == {"firstName": "Ada", "age": 30}
```

---

## Performance & Benchmarks

Measured in-process via `httpx.ASGITransport` over 2,000 sequential requests (after 50 warmup requests) on Python 3.12.3, comparing a raw `FastAPI` route against a NestAPI `@Controller` with `@Injectable` DI resolution and `RequestContextMiddleware`:

| Framework | Throughput | Avg Latency | Overhead |
| :--- | :--- | :--- | :--- |
| **Raw FastAPI** | `2,221.5 req/s` | `0.4502 ms/req` | baseline |
| **NestAPI (`nestapi-framework`)** | `1,694.8 req/s` | `0.5900 ms/req` | `+0.14 ms/req` |

---

## Official Documentation

Read the complete guides, tutorials, and API documentation at **[https://nestapi-org.github.io/](https://nestapi-org.github.io/)**.

| Documentation | Description |
| :--- | :--- |
| [Getting Started](https://nestapi-org.github.io/docs/getting-started/) | Installation and first application |
| [Project Structure](https://nestapi-org.github.io/docs/project-structure/) | Generated `src/` layout and conventions |
| [Apps & Hybrid Architecture](https://nestapi-org.github.io/docs/apps/) | `@App`, `NestAPI.register_apps()`, and `discover_apps()` |
| [CLI Scaffolding](https://nestapi-org.github.io/docs/cli/) | Project, app, and CRUD resource generation |
| [Modules & Encapsulation](https://nestapi-org.github.io/docs/modules/) | Modular architecture and exports |
| [Dependency Injection](https://nestapi-org.github.io/docs/dependency-injection/) | IoC container and provider scopes |
| [Database Integration](https://nestapi-org.github.io/docs/prisma-orm/) | Prisma ORM and `@Transactional()` |
| [Request Lifecycle](https://nestapi-org.github.io/docs/aop-lifecycle/) | Guards, Interceptors, Pipes, Filters, and Hooks |
| [API Reference](https://nestapi-org.github.io/docs/api-reference/) | Complete framework API reference |
| [Advanced Guides](https://nestapi-org.github.io/docs/n-plus-one-and-pagination/) | DataLoaders, concurrency, and strict DTOs |

---

## API Reference

| Category | Key Symbols |
| :--- | :--- |
| **Core & Apps** | `NestAPI`, `discover_apps`, `@App`, `AppFactory`, `Application`, `DIContainer`, `@Module`, `@Global`, `@Injectable`, `@Controller`, `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete` |
| **AOP, Pipes & Lifecycle** | `@UseGuards`, `CanActivate`, `@UseInterceptors`, `Interceptor`, `CallHandler`, `@UsePipes`, `PipeTransform`, `ArgumentMetadata`, `@UseFilters`, `@Catch`, `ExceptionFilter`, `@Public`, `@Roles`, `@SetMetadata`, `NestMiddleware`, `MiddlewareConsumer`, `OnModuleInit`, `OnApplicationBootstrap`, `OnModuleDestroy`, `BeforeApplicationShutdown`, `OnApplicationShutdown` |
| **Database & N+1** | `PrismaModule`, `PrismaService`, `PrismaConfig`, `BaseRepository`, `@Transactional`, `BaseDataLoader`, `QueryProfilerInterceptor`, `NPlusOneDetectedException`, `CursorPageQuery`, `PaginatedResponse` |
| **Typing & Concurrency** | `BaseDTO`, `ImmutableDTO`, `ApiResponse`, `ErrorResponse`, `RequestContext`, `RequestContextMiddleware`, `AsyncTaskRunner`, `@Timeout`, `@Retry`, `@RunInThreadPool` |

---

## Technology Stack

- **FastAPI** — ASGI routing & OpenAPI 3.1 schema generation
- **Pydantic v2** — Strict validation & serialization
- **Starlette & Uvicorn** — High-performance async HTTP server
- **Prisma ORM** — Type-safe database client & interactive transactions
- **Typer** — Developer scaffolding CLI
- **AnyIO & `asyncio.TaskGroup`** — Structured async concurrency
- **Ruff & MyPy (`--strict`)** — Code quality & PEP 561 static type safety

---

## Contributing

Contributions are welcome! Please review [CONTRIBUTING.md](https://github.com/shakib5560/NestAPI/blob/main/CONTRIBUTING.md) before opening a pull request.

```bash
git clone https://github.com/shakib5560/NestAPI.git
cd NestAPI
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

ruff check .
ruff format --check .
mypy src
pytest -v
```

---

## License

This project is licensed under the **MIT License** — see [LICENSE](https://github.com/shakib5560/NestAPI/blob/main/LICENSE) for details.
