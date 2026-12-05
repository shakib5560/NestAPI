---
title: Introduction & Installation
description: Get started with NestAPI (nestapi-framework) — an enterprise OOP framework on top of FastAPI.
---

**NestAPI** (`nestapi-framework` on PyPI, `nestapi_framework` Python import package) is a NestJS-inspired, object-oriented framework built cleanly on top of **FastAPI**, **Pydantic v2**, and **Starlette**.

It ships with a PEP 561 `py.typed` marker for strict static typing (`mypy --strict` / `pyright`).

## Installation

We strongly recommend using a virtual environment. Some Linux distributions (Ubuntu 23.04+, Debian 12+) enforce PEP 668 and will refuse `pip install` outside a venv on the system interpreter.

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# Core framework
pip install nestapi-framework

# With Prisma ORM support
pip install "nestapi-framework[prisma]"

# With JWT authentication support
pip install "nestapi-framework[jwt]"
```

**Requirements:** Python `3.11+`

Verify the installation and check the version:

```bash
nestapi --version
# nestapi-framework 0.2.0
```

## Scaffold a New Project

The fastest way to start is `nestapi new`:

```bash
nestapi new my-service
```

This launches an interactive prompt to choose your database (PostgreSQL, MySQL, or SQLite) and generates a complete, runnable project structure. See [Project Structure](/docs/project-structure) for the full layout.

Then start the development server:

```bash
nestapi dev
```

## Quick Start (Manual)

If you prefer to wire things up yourself:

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

Visit `http://127.0.0.1:8000/docs` to view the native FastAPI Swagger UI.

## Escape Hatch to FastAPI

`Application.get_fastapi_instance()` returns the underlying `FastAPI` instance so you can mount existing FastAPI routers, lifespan hooks, or Starlette extensions at any time.
