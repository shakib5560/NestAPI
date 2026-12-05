<div align="center">

<img src="https://raw.githubusercontent.com/shakib5560/NestAPI/main/nestapi.svg" alt="NestAPI Logo" width="96" height="71" />

# NestAPI

### Enterprise Architecture for FastAPI

An enterprise-grade, NestJS-inspired, object-oriented Python framework built on top of **FastAPI**, **Pydantic v2**, and **Starlette** — bringing modular architecture, IoC Dependency Injection, Prisma ORM, N+1 prevention, and strict type safety to production APIs.

[![PyPI](https://img.shields.io/pypi/v/nestapi-framework?style=flat-square&color=10B981&label=PyPI)](https://pypi.org/project/nestapi-framework/)
[![Downloads](https://img.shields.io/pypi/dm/nestapi-framework?style=flat-square&color=059669&label=Downloads)](https://pypi.org/project/nestapi-framework/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Typing: PEP 561](https://img.shields.io/badge/typing-PEP%20561%20(py.typed)-3178C6?style=flat-square)](https://github.com/shakib5560/NestAPI/blob/main/src/nestapi_framework/py.typed)
[![Docs](https://img.shields.io/badge/docs-nestapi--org.github.io-F0144A?style=flat-square)](https://nestapi-org.github.io/)
[![License: MIT](https://img.shields.io/badge/license-MIT-111827?style=flat-square)](https://github.com/shakib5560/NestAPI/blob/main/LICENSE)

[Documentation](https://nestapi-org.github.io/) · [PyPI](https://pypi.org/project/nestapi-framework/) · [Quick Start](#quick-start) · [Benchmarks](#performance--benchmarks) · [API Reference](#api-reference)

</div>

---

## Key Features

- **Modular Architecture (`@Module`)** — Organize domains into encapsulated modules with `imports`, `controllers`, `providers`, `exports`, module re-exporting, and circular dependency detection. Mark a module `@Global()` to broadcast its exports application-wide without repetitive imports.
- **IoC Dependency Injection (`@Injectable`)** — Type-hint-driven constructor injection supporting `Scope.SINGLETON`, `Scope.REQUEST`, `Scope.TRANSIENT`, `ClassProvider`, `ValueProvider`, and `FactoryProvider`.
- **Class-Based Controllers (`@Controller`)** — `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete` preserving native FastAPI parameter injection and automatic `/openapi.json` Swagger schemas.
- **Request Lifecycle & AOP** — Declarative `@UseGuards` (`CanActivate`), `@UseInterceptors` (`Interceptor`), `@UseFilters` + `@Catch` (`ExceptionFilter`), and class-based `NestMiddleware`.
- **Prisma ORM & `@Transactional()`** — Lifecycle-managed `PrismaService`, generic `BaseRepository[TModel, TCreateDTO, TUpdateDTO]`, and `contextvars`-propagated interactive transactions.
- **N+1 Query Elimination** — Request-scoped `BaseDataLoader[TKey, TValue]`, `QueryProfilerInterceptor`, and O(1) cursor pagination (`CursorPageQuery`, `PaginatedResponse[T]`).
- **Strict Type Safety (`py.typed`)** — `BaseDTO` (`strict=True`, `extra="forbid"`, `camelCase` JSON aliasing), `ImmutableDTO`, `ApiResponse[T]`, and PEP 561 `py.typed` verification.
- **Structured Async Concurrency** — `RequestContext` (`contextvars`), `AsyncTaskRunner` (`asyncio.TaskGroup`), `@Timeout`, `@Retry`, `@RunInThreadPool`, and formal app lifespan hooks.

---

## Installation

```bash
# Core framework
pip install nestapi-framework

# With Prisma ORM support
pip install "nestapi-framework[prisma]"
```

**Requirements:** Python `3.11+`

---

## Quick Start

```python
from nestapi_framework import AppFactory, Controller, Get, Injectable, Module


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


@Module(
    controllers=[GreetingController],
    providers=[GreetingService],
)
class AppModule:
    pass


app = AppFactory.create(AppModule, title="My NestAPI Service")
fastapi_app = app.get_fastapi_instance()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
```

Open `http://127.0.0.1:8000/docs` to view the auto-generated FastAPI Swagger UI.

---

## Architecture Overview

NestAPI structures every application into explicit, inspectable layers on top of FastAPI's ASGI runtime:

```text
HTTP Request
  │
  ▼
RequestContextMiddleware (contextvars: request_id, user, db_transaction, query_metrics)
  │
  ▼
NestMiddleware (configured via AppModule.configure(consumer))
  │
  ▼
Guards (@UseGuards -> CanActivate)
  │
  ▼
Interceptors Pre-Handler (@UseInterceptors -> Interceptor)
  │
  ▼
@Controller Handler (DIContainer resolves constructor dependencies)
  │
  ▼
Interceptors Post-Handler ──► Exception Filters (@Catch / @UseFilters on error)
  │
  ▼
FastAPI Response + Strict Pydantic v2 Serialization
```

---

## Dependency Injection Example

Constructor dependencies are resolved automatically from Python type hints without `Depends()` boilerplate:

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

---

## Global Modules

Marking a module with `@Global()` makes its `exports` automatically visible in every module in the application graph, without each feature module needing to list it in `imports`. Private providers (those absent from `exports`) are never leaked.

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


# UsersModule and OrdersModule never import CoreModule, but ConfigService
# is still injectable in both because CoreModule is global.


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

Decorator order does not matter — `@Global()` and `@Module()` can be stacked in either direction.

**Precedence** (highest to lowest): a module's own providers → explicitly imported module exports → global exports. A module that registers its own binding for a token shadows any `@Global()` module exporting the same token.

If two `@Global()` modules export the same token, `AppFactory.create` raises `NestAPIException` with a clear conflict message.

---

## Modular Architecture

Modules encapsulate providers by default. Only providers listed in `exports` are visible to importing modules, and `ModuleLoader` detects circular module imports at startup:

```python
from nestapi_framework import Module


@Module(
    imports=[CoreModule, UsersModule],
    controllers=[OrdersController],
    providers=[OrdersService],
    exports=[OrdersService],
)
class OrdersModule:
    pass
```

---

## Request Lifecycle

NestAPI provides class-based AOP primitives and formal async application lifecycle protocols (`OnModuleInit`, `OnApplicationBootstrap`, `OnModuleDestroy`, `BeforeApplicationShutdown`, `OnApplicationShutdown`):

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
    UnauthorizedException,
    UseFilters,
    UseGuards,
)


@Injectable()
class ApiKeyGuard(CanActivate):
    async def can_activate(self, context: ExecutionContext) -> bool:
        if context.get_request().headers.get("X-API-Key") != "secret-key":
            raise UnauthorizedException("Missing or invalid X-API-Key")
        return True


@Catch(ValueError)
class ValueErrorFilter(ExceptionFilter):
    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        return JSONResponse(status_code=400, content={"message": str(exception)})


@Controller("/secure")
@UseFilters(ValueErrorFilter)
class SecureController:
    @Get("/")
    @UseGuards(ApiKeyGuard)
    async def status(self) -> dict[str, str]:
        return {"status": "authorized"}
```

---

## Prisma ORM & Transaction Management

`PrismaModule.for_root()` exports a lifecycle-managed `PrismaService` that connects on `on_module_init()` and disconnects on `on_application_shutdown()`. Use `BaseRepository` and `@Transactional()` for type-safe CRUD and `contextvars`-propagated Unit-of-Work transactions:

By default `PrismaModule.for_root()` is also a `@Global()` module, so importing it once in `AppModule` makes `PrismaService` injectable everywhere — no per-module re-imports needed. Pass `is_global=False` to opt into the strict explicit-import model.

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


# is_global=True (default): import PrismaModule only once in AppModule.
# PrismaService is then injectable in every feature module automatically.
@Module(
    imports=[PrismaModule.for_root(log_queries=True)],  # is_global=True by default
    providers=[UserRepository, UserService],
)
class UsersModule:
    pass
```

---

## CLI Usage

Installing `nestapi-framework` registers both `nestapi` and `nestapi-framework` CLI commands:

```bash
# Scaffold a new project
nestapi new my-service

# Generate a module (module + controller + service)
nestapi g module users

# Generate individual resources
nestapi g controller orders
nestapi g service orders
```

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

## 📚 Official Documentation

Read the complete guides, tutorials, and API documentation at **[https://nestapi-org.github.io/](https://nestapi-org.github.io/)**.

| Documentation | Description |
| :--- | :--- |
| [Getting Started](https://nestapi-org.github.io/docs/getting-started/) | Installation and first application |
| [CLI Scaffolding](https://nestapi-org.github.io/docs/cli/) | Project and resource generation |
| [Modules & Encapsulation](https://nestapi-org.github.io/docs/modules/) | Modular architecture and exports |
| [Dependency Injection](https://nestapi-org.github.io/docs/dependency-injection/) | IoC container and provider scopes |
| [Database Integration](https://nestapi-org.github.io/docs/prisma-orm/) | Prisma ORM and `@Transactional()` |
| [Request Lifecycle](https://nestapi-org.github.io/docs/aop-lifecycle/) | Guards, Interceptors, Filters and Hooks |
| [API Reference](https://nestapi-org.github.io/docs/api-reference/) | Complete framework API reference |
| [Advanced Guides](https://nestapi-org.github.io/docs/n-plus-one-and-pagination/) | DataLoaders, concurrency and strict DTOs |

---

## API Reference

| Category | Key Symbols |
| :--- | :--- |
| **Core & Decorators** | `AppFactory`, `Application`, `DIContainer`, `@Module`, `@Global`, `@Injectable`, `@Controller`, `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete` |
| **AOP & Lifecycle** | `@UseGuards`, `CanActivate`, `@UseInterceptors`, `Interceptor`, `CallHandler`, `@UseFilters`, `@Catch`, `ExceptionFilter`, `NestMiddleware`, `MiddlewareConsumer`, `OnModuleInit`, `OnApplicationBootstrap`, `OnModuleDestroy`, `BeforeApplicationShutdown`, `OnApplicationShutdown` |
| **Database & N+1** | `PrismaModule`, `PrismaService`, `PrismaConfig`, `BaseRepository`, `@Transactional`, `BaseDataLoader`, `QueryProfilerInterceptor`, `NPlusOneDetectedException`, `CursorPageQuery`, `PaginatedResponse` |
| **Typing & Concurrency** | `BaseDTO`, `ImmutableDTO`, `ApiResponse`, `ErrorResponse`, `RequestContext`, `RequestContextMiddleware`, `AsyncTaskRunner`, `@Timeout`, `@Retry`, `@RunInThreadPool` |

See the [Task Manager Example](https://github.com/shakib5560/NestAPI/blob/main/examples/task_manager/main.py) for a complete working CRUD API.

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
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

ruff check .
ruff format --check .
mypy src
pytest -v
```

---

## License

This project is licensed under the **MIT License** — see [LICENSE](https://github.com/shakib5560/NestAPI/blob/main/LICENSE) for details.
