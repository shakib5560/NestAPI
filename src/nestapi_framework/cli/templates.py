from __future__ import annotations


def pascal_case(name: str) -> str:
    """Convert kebab/snake/slash-separated name segment to PascalCase."""
    return "".join(p.capitalize() for p in name.replace("-", "_").split("_") if p)


def snake_case(name: str) -> str:
    """Convert kebab/camel name segment to snake_case."""
    return name.replace("-", "_").lower()


def singular_name(snake: str) -> str:
    """Return a clean singular form of a snake_case plural resource name."""
    if snake.endswith("ies") and len(snake) > 3:
        return snake[:-3] + "y"
    if snake.endswith(("ses", "xes", "zes", "ches", "shes")) and len(snake) > 3:
        return snake[:-2]
    if snake.endswith("s") and not snake.endswith("ss") and len(snake) > 1:
        return snake[:-1]
    return snake


# ---------------------------------------------------------------------------
# Standalone component templates (used by `nestapi g ...`)
# ---------------------------------------------------------------------------
STANDALONE_TEMPLATES: dict[str, str] = {
    "guard": """\
from __future__ import annotations

from nestapi_framework import CanActivate, ExecutionContext, Injectable


@Injectable()
class {Pascal}Guard(CanActivate):
    \"\"\"Authorization guard for {snake}.\"\"\"

    async def can_activate(self, context: ExecutionContext) -> bool:
        # TODO: implement guard logic
        return True
""",
    "middleware": """\
from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from nestapi_framework import Injectable, NestMiddleware


@Injectable()
class {Pascal}Middleware(NestMiddleware):
    \"\"\"ASGI middleware for {snake}.\"\"\"

    async def use(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # TODO: implement middleware logic
        return await call_next(request)
""",
    "interceptor": """\
from __future__ import annotations

from typing import Any

from nestapi_framework import CallHandler, ExecutionContext, Injectable, Interceptor


@Injectable()
class {Pascal}Interceptor(Interceptor):
    \"\"\"Interceptor for {snake}.\"\"\"

    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        # TODO: implement pre-logic
        result = await next_handler.handle()
        # TODO: implement post-logic
        return result
""",
    "pipe": """\
from __future__ import annotations

from typing import Any

from nestapi_framework import ArgumentMetadata, Injectable, PipeTransform


@Injectable()
class {Pascal}Pipe(PipeTransform):
    \"\"\"Validation / transformation pipe for {snake}.\"\"\"

    async def transform(self, value: Any, metadata: ArgumentMetadata) -> Any:
        # TODO: implement pipe transformation
        return value
""",
    "filter": """\
from __future__ import annotations

from fastapi.responses import JSONResponse

from nestapi_framework import Catch, ExceptionFilter, ExecutionContext, HttpException


@Catch(HttpException)
class {Pascal}Filter(ExceptionFilter):
    \"\"\"Exception filter for {snake}.\"\"\"

    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        exc = exception if isinstance(exception, HttpException) else HttpException(500)
        return JSONResponse(
            status_code=exc.status_code,
            content={{"statusCode": exc.status_code, "message": str(exc.detail)}},
        )
""",
    "service": """\
from __future__ import annotations

from nestapi_framework import Injectable


@Injectable()
class {Pascal}Service:
    \"\"\"Business logic for {snake}.\"\"\"

    async def find_all(self) -> list[dict[str, str]]:
        return [{{"resource": "{snake}", "status": "ok"}}]
""",
    "controller": """\
from __future__ import annotations

from nestapi_framework import Controller, Get

from .{service_import} import {ServicePascal}Service


@Controller("/{snake}", tags=["{Pascal}"])
class {Pascal}Controller:
    \"\"\"HTTP controller for {snake}.\"\"\"

    def __init__(self, service: {ServicePascal}Service) -> None:
        self._service = service

    @Get("/")
    async def find_all(self) -> list[dict[str, str]]:
        return await self._service.find_all()
""",
    "module": """\
from __future__ import annotations

from nestapi_framework import Module

from .{snake}_controller import {Pascal}Controller
from .{snake}_service import {Pascal}Service


@Module(
    controllers=[{Pascal}Controller],
    providers=[{Pascal}Service],
    exports=[{Pascal}Service],
)
class {Pascal}Module:
    pass
""",
}


# ---------------------------------------------------------------------------
# App & CRUD Resource templates (`src/apps/<name>/...`)
# ---------------------------------------------------------------------------
APP_TEMPLATE = """\
from __future__ import annotations

from nestapi_framework import App

from .controller import {Pascal}Controller
from .service import {Pascal}Service


@App(
    name="{snake}",
    tags=["{Pascal}"],
    controllers=[{Pascal}Controller],
    providers=[{Pascal}Service],
    exports=[{Pascal}Service],
)
class {Pascal}App:
    \"\"\"Domain application for {snake}.\"\"\"
"""

APP_CONTROLLER_TEMPLATE = """\
from __future__ import annotations

from nestapi_framework import Controller, Get

from .service import {Pascal}Service


@Controller("/{snake}", tags=["{Pascal}"])
class {Pascal}Controller:
    \"\"\"HTTP endpoints for {snake}.\"\"\"

    def __init__(self, service: {Pascal}Service) -> None:
        self._service = service

    @Get("/")
    async def health(self) -> dict[str, str]:
        return await self._service.status()
"""

APP_SERVICE_TEMPLATE = """\
from __future__ import annotations

from nestapi_framework import Injectable


@Injectable()
class {Pascal}Service:
    \"\"\"Business logic for {snake}.\"\"\"

    async def status(self) -> dict[str, str]:
        return {{"app": "{snake}", "status": "ok"}}
"""

APP_TEST_TEMPLATE = """\
from __future__ import annotations

from fastapi.testclient import TestClient

from main import fastapi_app


def test_{snake}_status() -> None:
    with TestClient(fastapi_app) as client:
        response = client.get("/{snake}/")
        assert response.status_code == 200
        assert response.json()["app"] == "{snake}"
"""

CRUD_CREATE_DTO_TEMPLATE = """\
from __future__ import annotations

from pydantic import BaseModel, Field


class Create{SingularPascal}Dto(BaseModel):
    \"\"\"Request payload for creating a {singular}.\"\"\"

    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
"""

CRUD_UPDATE_DTO_TEMPLATE = """\
from __future__ import annotations

from pydantic import BaseModel, Field


class Update{SingularPascal}Dto(BaseModel):
    \"\"\"Request payload for partially updating a {singular}.\"\"\"

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
"""

CRUD_ENTITY_TEMPLATE = """\
from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field


class {SingularPascal}(BaseModel):
    \"\"\"Domain entity and response schema for {singular}.\"\"\"

    id: int
    name: str
    description: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
"""

CRUD_SERVICE_TEMPLATE = """\
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from nestapi_framework import Injectable, NotFoundException

from database.prisma_service import DatabaseService

from .dto.create_{singular} import Create{SingularPascal}Dto
from .dto.update_{singular} import Update{SingularPascal}Dto
from .entities.{singular} import {SingularPascal}


@Injectable()
class {Pascal}Service:
    \"\"\"Business logic and persistence orchestration for {snake}.\"\"\"

    _MODEL_NAME = "{singular}"

    def __init__(self, db: DatabaseService) -> None:
        self._db = db
        self._store: dict[int, {SingularPascal}] = {{}}
        self._next_id = 1

    def _prisma_delegate(self) -> Any | None:
        if not self._db.is_connected or self._db.client is None:
            return None
        return getattr(self._db.client, self._MODEL_NAME, None)

    async def create(self, dto: Create{SingularPascal}Dto) -> {SingularPascal}:
        delegate = self._prisma_delegate()
        if delegate is not None:
            record = await delegate.create(data=dto.model_dump(exclude_none=True))
            return {SingularPascal}.model_validate(record, from_attributes=True)

        now = datetime.now(timezone.utc)
        entity = {SingularPascal}(
            id=self._next_id,
            name=dto.name,
            description=dto.description,
            created_at=now,
            updated_at=now,
        )
        self._store[self._next_id] = entity
        self._next_id += 1
        return entity

    async def find_all(self, *, skip: int = 0, limit: int = 20) -> list[{SingularPascal}]:
        delegate = self._prisma_delegate()
        if delegate is not None:
            records = await delegate.find_many(skip=skip, take=limit)
            return [
                {SingularPascal}.model_validate(r, from_attributes=True) for r in records
            ]

        items = list(self._store.values())
        return items[skip : skip + limit]

    async def find_one(self, item_id: int) -> {SingularPascal}:
        delegate = self._prisma_delegate()
        if delegate is not None:
            record = await delegate.find_unique(where={{"id": item_id}})
            if record is None:
                raise NotFoundException(f"{SingularPascal} {{item_id}} not found")
            return {SingularPascal}.model_validate(record, from_attributes=True)

        entity = self._store.get(item_id)
        if entity is None:
            raise NotFoundException(f"{SingularPascal} {{item_id}} not found")
        return entity

    async def update(self, item_id: int, dto: Update{SingularPascal}Dto) -> {SingularPascal}:
        existing = await self.find_one(item_id)
        updates = dto.model_dump(exclude_unset=True)

        delegate = self._prisma_delegate()
        if delegate is not None:
            record = await delegate.update(where={{"id": item_id}}, data=updates)
            return {SingularPascal}.model_validate(record, from_attributes=True)

        updated = existing.model_copy(
            update={{**updates, "updated_at": datetime.now(timezone.utc)}}
        )
        self._store[item_id] = updated
        return updated

    async def remove(self, item_id: int) -> dict[str, Any]:
        await self.find_one(item_id)

        delegate = self._prisma_delegate()
        if delegate is not None:
            await delegate.delete(where={{"id": item_id}})
            return {{"deleted": True, "id": item_id}}

        del self._store[item_id]
        return {{"deleted": True, "id": item_id}}
"""

CRUD_CONTROLLER_TEMPLATE = """\
from __future__ import annotations

from typing import Any

from fastapi import Query
from nestapi_framework import Controller, Delete, Get, Patch, Post

from .dto.create_{singular} import Create{SingularPascal}Dto
from .dto.update_{singular} import Update{SingularPascal}Dto
from .entities.{singular} import {SingularPascal}
from .service import {Pascal}Service


@Controller("/{snake}", tags=["{Pascal}"])
class {Pascal}Controller:
    \"\"\"CRUD HTTP controller for {snake}.\"\"\"

    def __init__(self, service: {Pascal}Service) -> None:
        self._service = service

    @Post("/", status_code=201, response_model={SingularPascal})
    async def create(self, body: Create{SingularPascal}Dto) -> {SingularPascal}:
        return await self._service.create(body)

    @Get("/", response_model=list[{SingularPascal}])
    async def find_all(
        self,
        skip: int = Query(default=0, ge=0),
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[{SingularPascal}]:
        return await self._service.find_all(skip=skip, limit=limit)

    @Get("/{{item_id}}", response_model={SingularPascal})
    async def find_one(self, item_id: int) -> {SingularPascal}:
        return await self._service.find_one(item_id)

    @Patch("/{{item_id}}", response_model={SingularPascal})
    async def update(
        self, item_id: int, body: Update{SingularPascal}Dto
    ) -> {SingularPascal}:
        return await self._service.update(item_id, body)

    @Delete("/{{item_id}}")
    async def remove(self, item_id: int) -> dict[str, Any]:
        return await self._service.remove(item_id)
"""

CRUD_TEST_TEMPLATE = """\
from __future__ import annotations

from fastapi.testclient import TestClient

from main import fastapi_app


def test_{snake}_crud_lifecycle() -> None:
    with TestClient(fastapi_app) as client:
        # Create
        create_resp = client.post(
            "/{snake}/",
            json={{"name": "Sample {SingularPascal}", "description": "Test item"}},
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        item_id = created["id"]
        assert created["name"] == "Sample {SingularPascal}"

        # List
        list_resp = client.get("/{snake}/")
        assert list_resp.status_code == 200
        assert any(item["id"] == item_id for item in list_resp.json())

        # Get by ID
        get_resp = client.get(f"/{snake}/{{item_id}}")
        assert get_resp.status_code == 200
        assert get_resp.json()["id"] == item_id

        # Update
        patch_resp = client.patch(
            f"/{snake}/{{item_id}}",
            json={{"name": "Updated {SingularPascal}"}},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["name"] == "Updated {SingularPascal}"

        # Delete
        del_resp = client.delete(f"/{snake}/{{item_id}}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        # Confirm 404 after delete
        missing_resp = client.get(f"/{snake}/{{item_id}}")
        assert missing_resp.status_code == 404
"""


# ---------------------------------------------------------------------------
# Project scaffold templates (`nestapi new <project>`)
# ---------------------------------------------------------------------------
PRISMA_BODY = """\
generator client {{
  provider             = "prisma-client-py"
  interface            = "asyncio"
  recursive_type_depth = 5
}}

model User {{
  id        Int      @id @default(autoincrement())
  name      String
  email     String   @unique
  createdAt DateTime @default(now())
  updatedAt DateTime @updatedAt
}}
"""

PRISMA_SCHEMAS: dict[str, str] = {
    k: (
        f'datasource db {{\n  provider = "{k}"\n  url      = env("DATABASE_URL")\n}}\n\n'
        + PRISMA_BODY
    )
    for k in ("sqlite", "postgresql", "mysql")
}

DB_URLS: dict[str, str] = {
    "sqlite": 'DATABASE_URL="file:./dev.db"',
    "postgresql": 'DATABASE_URL="postgresql://user:password@localhost:5432/{project}"',
    "mysql": 'DATABASE_URL="mysql://user:password@localhost:3306/{project}"',
}

GITIGNORE = (
    "__pycache__/\n*.pyc\n*.pyo\n.venv/\nvenv/\n.env\n*.db\n*.sqlite\n"
    "dist/\nbuild/\n*.egg-info/\n.mypy_cache/\n.ruff_cache/\n"
    ".pytest_cache/\nnode_modules/\nprisma/migrations/\n"
)

S_MAIN = """\
from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from app import create_app  # noqa: E402

nest_app = create_app()
fastapi_app = nest_app.get_fastapi_instance()

if __name__ == "__main__":
    nest_app.run(host="127.0.0.1", port=8000)
"""

S_APP = """\
from __future__ import annotations

from nestapi_framework import NestAPI

from apps.users.app import UsersApp
from common.filters.http_exception_filter import HttpExceptionFilter
from common.interceptors.timing_interceptor import TimingInterceptor
from common.middleware.request_logger import RequestLoggerMiddleware
from config.settings import config_module
from database.database import database_module


def create_app() -> NestAPI:
    \"\"\"Create and configure the NestAPI application.\"\"\"
    app = NestAPI(
        title="{pascal} API",
        version="0.1.0",
        imports=[config_module, database_module],
    )

    app.register_apps([
        UsersApp,
    ])

    app.register_middleware(RequestLoggerMiddleware, routes=["*"])
    app.use_global_interceptors(TimingInterceptor)
    app.use_global_filters(HttpExceptionFilter)
    return app
"""

S_CONFIG_ENV = """\
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Environment:
    \"\"\"Typed runtime environment settings.\"\"\"

    app_name: str
    app_env: str
    debug: bool
    database_url: str

    @classmethod
    def from_env(cls) -> Environment:
        return cls(
            app_name=os.getenv("APP_NAME", "{project}"),
            app_env=os.getenv("APP_ENV", "development"),
            debug=os.getenv("APP_DEBUG", "true").lower() == "true",
            database_url=os.getenv("DATABASE_URL", ""),
        )
"""

S_CONFIG_SETTINGS = """\
from __future__ import annotations

from nestapi_framework import ConfigModule

config_module = ConfigModule.for_root(env_file=".env", is_global=True)
"""

S_DB_CLIENT = """\
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("app.database")


def create_prisma_client(datasource_url: str | None = None) -> Any | None:
    \"\"\"Create a Prisma client instance if `prisma` is installed and generated.

    Returns ``None`` with setup instructions if the Prisma Python client is not
    yet installed or generated.
    \"\"\"
    try:
        from prisma import Prisma  # type: ignore[import-not-found]
    except ImportError:
        logger.info(
            "Prisma client not installed. Install with `pip install 'nestapi-framework[prisma]'` "
            "and run `nestapi db generate` to enable database persistence."
        )
        return None
    except RuntimeError:
        logger.info(
            "Prisma client has not been generated yet. Run `nestapi db generate` to generate it."
        )
        return None

    if datasource_url:
        return Prisma(datasource={{"url": datasource_url}})
    return Prisma()
"""

S_DB_PRISMA_SERVICE = """\
from __future__ import annotations

import logging
from typing import Any

from nestapi_framework import (
    Injectable,
    OnApplicationShutdown,
    OnModuleInit,
    Scope,
)

from config.environment import Environment

from .prisma_client import create_prisma_client

logger = logging.getLogger("app.database")


@Injectable(scope=Scope.SINGLETON)
class DatabaseService(OnModuleInit, OnApplicationShutdown):
    \"\"\"Centralized, lifecycle-managed Prisma database provider.\"\"\"

    def __init__(self) -> None:
        env = Environment.from_env()
        self._client: Any | None = create_prisma_client(env.database_url or None)
        self._connected = False

    @property
    def client(self) -> Any | None:
        \"\"\"Return the underlying Prisma client instance, or None if not configured.\"\"\"
        return self._client

    @property
    def is_connected(self) -> bool:
        \"\"\"Return True when the database connection is active.\"\"\"
        return self._connected

    async def on_module_init(self) -> None:
        if self._client is not None and not self._connected:
            await self._client.connect()
            self._connected = True
            logger.info("Connected to database via Prisma.")

    async def on_application_shutdown(self) -> None:
        if self._client is not None and self._connected:
            await self._client.disconnect()
            self._connected = False
            logger.info("Disconnected from database.")
"""

S_DB_MODULE = """\
from __future__ import annotations

from nestapi_framework import Global, Module

from .prisma_service import DatabaseService


@Global()
@Module(
    providers=[DatabaseService],
    exports=[DatabaseService],
)
class DatabaseModule:
    \"\"\"Global database module providing `DatabaseService` across all apps.\"\"\"


database_module = DatabaseModule
"""

S_AUTH_GUARD = """\
from __future__ import annotations

from nestapi_framework import (
    CanActivate,
    ExecutionContext,
    Injectable,
    UnauthorizedException,
    is_public,
)


@Injectable()
class ApiKeyGuard(CanActivate):
    \"\"\"Reusable guard checking `X-API-Key` unless route is marked `@Public()`.\"\"\"

    async def can_activate(self, context: ExecutionContext) -> bool:
        if is_public(context.get_handler()) or is_public(context.get_class()):
            return True
        api_key = context.get_request().headers.get("X-API-Key")
        if not api_key:
            raise UnauthorizedException("Missing X-API-Key header")
        return True
"""

S_ROLES_GUARD = """\
from __future__ import annotations

from nestapi_framework import (
    CanActivate,
    ExecutionContext,
    ForbiddenException,
    Injectable,
    get_roles,
)


@Injectable()
class RolesGuard(CanActivate):
    \"\"\"Role-based access control guard reading `@Roles(...)` metadata.\"\"\"

    async def can_activate(self, context: ExecutionContext) -> bool:
        required = get_roles(context.get_handler()) or get_roles(context.get_class())
        if not required:
            return True
        role = context.get_request().headers.get("X-User-Role", "")
        if role not in required:
            raise ForbiddenException("Insufficient permissions")
        return True
"""

S_REQUEST_LOGGER = """\
from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from nestapi_framework import Injectable, NestMiddleware

logger = logging.getLogger("app.middleware")


@Injectable()
class RequestLoggerMiddleware(NestMiddleware):
    \"\"\"Logs incoming requests and attaches an `X-Request-ID` header.\"\"\"

    async def use(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        logger.info("[%s] %s %s", request_id, request.method, request.url.path)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
"""

S_TIMING = """\
from __future__ import annotations

import time
from typing import Any

from nestapi_framework import CallHandler, ExecutionContext, Injectable, Interceptor


@Injectable()
class TimingInterceptor(Interceptor):
    \"\"\"Records handler execution duration on `request.state.elapsed_ms`.\"\"\"

    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        start = time.perf_counter()
        result = await next_handler.handle()
        elapsed = (time.perf_counter() - start) * 1000
        context.get_request().state.elapsed_ms = elapsed
        return result
"""

S_STRIP_PIPE = """\
from __future__ import annotations

from typing import Any

from nestapi_framework import ArgumentMetadata, Injectable, PipeTransform


@Injectable()
class StripWhitespacePipe(PipeTransform):
    \"\"\"Trims leading and trailing whitespace on string arguments.\"\"\"

    async def transform(self, value: Any, metadata: ArgumentMetadata) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value
"""

S_HTTP_FILTER = """\
from __future__ import annotations

from fastapi.responses import JSONResponse

from nestapi_framework import Catch, ExceptionFilter, ExecutionContext, HttpException


@Catch(HttpException)
class HttpExceptionFilter(ExceptionFilter):
    \"\"\"Formats `HttpException` instances into consistent JSON error payloads.\"\"\"

    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        exc = exception if isinstance(exception, HttpException) else HttpException(500)
        return JSONResponse(
            status_code=exc.status_code,
            content={"statusCode": exc.status_code, "message": exc.detail},
        )
"""

S_COMMON_DECORATORS = """\
from __future__ import annotations

from nestapi_framework import Public, Roles, SetMetadata

__all__ = ["Public", "Roles", "SetMetadata"]
"""

S_COMMON_EXCEPTIONS = """\
from __future__ import annotations

from nestapi_framework import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    HttpException,
    NotFoundException,
    UnauthorizedException,
)

__all__ = [
    "BadRequestException",
    "ConflictException",
    "ForbiddenException",
    "HttpException",
    "NotFoundException",
    "UnauthorizedException",
]
"""

S_USERS_CREATE_DTO = """\
from __future__ import annotations

from pydantic import BaseModel, Field


class CreateUserDto(BaseModel):
    \"\"\"Payload for creating a user.\"\"\"

    name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=200)
"""

S_USERS_UPDATE_DTO = """\
from __future__ import annotations

from pydantic import BaseModel, Field


class UpdateUserDto(BaseModel):
    \"\"\"Payload for updating a user.\"\"\"

    name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, min_length=3, max_length=200)
"""

S_USERS_ENTITY = """\
from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field


class User(BaseModel):
    \"\"\"User entity and API response schema.\"\"\"

    id: int
    name: str
    email: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
"""

S_USERS_SERVICE = """\
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from nestapi_framework import Injectable, NotFoundException

from database.prisma_service import DatabaseService

from .dto.create_user import CreateUserDto
from .dto.update_user import UpdateUserDto
from .entities.user import User


@Injectable()
class UsersService:
    \"\"\"Business logic for managing users.\"\"\"

    def __init__(self, db: DatabaseService) -> None:
        self._db = db
        self._store: dict[int, User] = {}
        self._next_id = 1

    def _prisma_delegate(self) -> Any | None:
        if not self._db.is_connected or self._db.client is None:
            return None
        return getattr(self._db.client, "user", None)

    async def find_all(self, *, skip: int = 0, limit: int = 20) -> list[User]:
        delegate = self._prisma_delegate()
        if delegate is not None:
            records = await delegate.find_many(skip=skip, take=limit)
            return [User.model_validate(r, from_attributes=True) for r in records]
        return list(self._store.values())[skip : skip + limit]

    async def find_one(self, user_id: int) -> User:
        delegate = self._prisma_delegate()
        if delegate is not None:
            record = await delegate.find_unique(where={"id": user_id})
            if record is None:
                raise NotFoundException(f"User {user_id} not found")
            return User.model_validate(record, from_attributes=True)

        user = self._store.get(user_id)
        if user is None:
            raise NotFoundException(f"User {user_id} not found")
        return user

    async def create(self, dto: CreateUserDto) -> User:
        delegate = self._prisma_delegate()
        if delegate is not None:
            record = await delegate.create(data=dto.model_dump())
            return User.model_validate(record, from_attributes=True)

        now = datetime.now(timezone.utc)
        user = User(
            id=self._next_id,
            name=dto.name,
            email=dto.email,
            created_at=now,
            updated_at=now,
        )
        self._store[self._next_id] = user
        self._next_id += 1
        return user

    async def update(self, user_id: int, dto: UpdateUserDto) -> User:
        existing = await self.find_one(user_id)
        updates = dto.model_dump(exclude_unset=True)
        delegate = self._prisma_delegate()
        if delegate is not None:
            record = await delegate.update(where={"id": user_id}, data=updates)
            return User.model_validate(record, from_attributes=True)

        updated = existing.model_copy(
            update={**updates, "updated_at": datetime.now(timezone.utc)}
        )
        self._store[user_id] = updated
        return updated

    async def remove(self, user_id: int) -> dict[str, Any]:
        await self.find_one(user_id)
        delegate = self._prisma_delegate()
        if delegate is not None:
            await delegate.delete(where={"id": user_id})
            return {"deleted": True, "id": user_id}
        del self._store[user_id]
        return {"deleted": True, "id": user_id}
"""

S_USERS_CONTROLLER = """\
from __future__ import annotations

from typing import Any

from fastapi import Query
from nestapi_framework import Controller, Delete, Get, Patch, Post

from .dto.create_user import CreateUserDto
from .dto.update_user import UpdateUserDto
from .entities.user import User
from .service import UsersService


@Controller("/users", tags=["Users"])
class UsersController:
    \"\"\"HTTP endpoints for users.\"\"\"

    def __init__(self, users_service: UsersService) -> None:
        self._users_service = users_service

    @Post("/", status_code=201, response_model=User)
    async def create(self, body: CreateUserDto) -> User:
        return await self._users_service.create(body)

    @Get("/", response_model=list[User])
    async def find_all(
        self,
        skip: int = Query(default=0, ge=0),
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[User]:
        return await self._users_service.find_all(skip=skip, limit=limit)

    @Get("/{user_id}", response_model=User)
    async def find_one(self, user_id: int) -> User:
        return await self._users_service.find_one(user_id)

    @Patch("/{user_id}", response_model=User)
    async def update(self, user_id: int, body: UpdateUserDto) -> User:
        return await self._users_service.update(user_id, body)

    @Delete("/{user_id}")
    async def remove(self, user_id: int) -> dict[str, Any]:
        return await self._users_service.remove(user_id)
"""

S_USERS_APP = """\
from __future__ import annotations

from nestapi_framework import App

from .controller import UsersController
from .service import UsersService


@App(
    name="users",
    tags=["Users"],
    controllers=[UsersController],
    providers=[UsersService],
    exports=[UsersService],
)
class UsersApp:
    \"\"\"Users domain application.\"\"\"
"""

S_USERS_TEST = """\
from __future__ import annotations

from fastapi.testclient import TestClient

from main import fastapi_app


def test_users_crud() -> None:
    with TestClient(fastapi_app) as client:
        r = client.post("/users/", json={"name": "Alice", "email": "alice@example.com"})
        assert r.status_code == 201
        user_id = r.json()["id"]

        r = client.get("/users/")
        assert r.status_code == 200
        assert any(u["id"] == user_id for u in r.json())
"""

S_TEST_APP = """\
from __future__ import annotations

from fastapi.testclient import TestClient

from main import fastapi_app


def test_openapi_schema_available() -> None:
    with TestClient(fastapi_app) as client:
        r = client.get("/openapi.json")
        assert r.status_code == 200
        assert "openapi" in r.json()


def test_users_endpoint_returns_list() -> None:
    with TestClient(fastapi_app) as client:
        r = client.get("/users/")
        assert r.status_code == 200
        assert isinstance(r.json(), list)
"""
