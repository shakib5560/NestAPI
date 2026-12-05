from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

from nestapi_framework import __version__

console = Console()

# ---------------------------------------------------------------------------
# Typer apps
# ---------------------------------------------------------------------------
app = typer.Typer(
    name="nestapi",
    help="NestAPI CLI — scaffold enterprise-grade FastAPI applications.",
    invoke_without_command=True,
    no_args_is_help=False,
)
generate_app = typer.Typer(
    name="generate",
    help="Generate NestAPI resources.",
    no_args_is_help=True,
)
db_app = typer.Typer(name="db", help="Prisma database commands.", no_args_is_help=True)
app.add_typer(generate_app, name="generate")
app.add_typer(generate_app, name="g", hidden=True)
app.add_typer(db_app, name="db")


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------
def _pascal(name: str) -> str:
    return "".join(p.capitalize() for p in name.replace("-", "_").split("_") if p)


def _snake(name: str) -> str:
    return name.replace("-", "_").lower()


def _write_file(path: Path, content: str) -> None:
    if path.exists():
        console.print(f"[yellow]SKIP[/]    {path} (already exists)")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    console.print(f"[green]CREATE[/]  {path}")


def _error(msg: str, code: int = 1) -> None:
    console.print(Panel(f"[red]{msg}[/]", title="[red]Error[/]", border_style="red"))
    raise typer.Exit(code)


def _check_prisma() -> None:
    if subprocess.run(["prisma", "--version"], capture_output=True).returncode != 0:
        _error(
            'Prisma CLI not found.\n\nInstall it with:\n  pip install "nestapi-framework[prisma]"'
        )


# ---------------------------------------------------------------------------
# Generator templates (keyed by artifact type)
# ---------------------------------------------------------------------------
_TEMPLATES: dict[str, str] = {
    "guard": """\
from __future__ import annotations

from nestapi_framework import CanActivate, ExecutionContext, Injectable


@Injectable()
class {Pascal}Guard(CanActivate):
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
    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        # TODO: implement pre-logic
        result = await next_handler.handle()
        # TODO: implement post-logic
        return result
""",
    "pipe": """\
from __future__ import annotations

from nestapi_framework import Injectable


@Injectable()
class {Pascal}Pipe:
    \"\"\"Validation / transformation pipe.\"\"\"

    def transform(self, value: object) -> object:
        # TODO: implement pipe transformation
        return value
""",
    "service": """\
from __future__ import annotations

from nestapi_framework import Injectable


@Injectable()
class {Pascal}Service:
    \"\"\"Business logic for {snake}.\"\"\"

    def find_all(self) -> list[dict[str, str]]:
        return [{{"resource": "{snake}", "status": "ok"}}]
""",
    "controller": """\
from __future__ import annotations

from nestapi_framework import Controller, Get

from .{snake}_service import {Pascal}Service


@Controller("/{snake}", tags=["{Pascal}"])
class {Pascal}Controller:
    def __init__(self, service: {Pascal}Service) -> None:
        self._service = service

    @Get("/")
    async def find_all(self) -> list[dict[str, str]]:
        return self._service.find_all()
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


def _render(key: str, pascal: str, snake: str) -> str:
    return _TEMPLATES[key].format(Pascal=pascal, snake=snake)


# ---------------------------------------------------------------------------
# Scaffold content: module-level strings so ruff line-length applies to code
# ---------------------------------------------------------------------------
_PRISMA_BODY = """\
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
_PRISMA_SCHEMA: dict[str, str] = {
    k: (
        f'datasource db {{\n  provider = "{k}"\n  url      = env("DATABASE_URL")\n}}\n\n'
        + _PRISMA_BODY
    )
    for k in ("sqlite", "postgresql", "mysql")
}

_DB_URL: dict[str, str] = {
    "sqlite": 'DATABASE_URL="file:./dev.db"',
    "postgresql": 'DATABASE_URL="postgresql://user:password@localhost:5432/{project}"',
    "mysql": 'DATABASE_URL="mysql://user:password@localhost:3306/{project}"',
}

_GITIGNORE = (
    "__pycache__/\n*.pyc\n*.pyo\n.venv/\nvenv/\n.env\n*.db\n*.sqlite\n"
    "dist/\nbuild/\n*.egg-info/\n.mypy_cache/\n.ruff_cache/\n"
    ".pytest_cache/\nnode_modules/\nprisma/migrations/\n"
)

# Scaffold source-file content stored as module-level variables
_S_APP_MAIN = """\
from __future__ import annotations

from nestapi_framework import AppFactory

from .app_module import AppModule

app = AppFactory.create(AppModule, title="{pascal} API", version="0.1.0")
fastapi_app = app.get_fastapi_instance()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
"""

_S_APP_MODULE = """\
from __future__ import annotations

from nestapi_framework import MiddlewareConsumer, Module, NestModule

from .common.middleware.request_logger import RequestLoggerMiddleware
from .config.settings import config_module
from .modules.users.users_module import UsersModule


@Module(
    imports=[config_module, UsersModule],
    providers=[RequestLoggerMiddleware],
)
class AppModule(NestModule):
    def configure(self, consumer: MiddlewareConsumer) -> None:
        consumer.apply(RequestLoggerMiddleware).for_routes("*")
"""

_S_SETTINGS = """\
from __future__ import annotations

from nestapi_framework import ConfigModule

config_module = ConfigModule.for_root(env_file=".env", is_global=True)
"""

_S_AUTH_GUARD = """\
from __future__ import annotations

from nestapi_framework import CanActivate, ExecutionContext, Injectable, UnauthorizedException


@Injectable()
class PlaceholderAuthGuard(CanActivate):
    \"\"\"Replace with JwtAuthGuard from nestapi_framework once JWT is configured.\"\"\"

    async def can_activate(self, context: ExecutionContext) -> bool:
        api_key = context.get_request().headers.get("X-API-Key")
        if not api_key:
            raise UnauthorizedException("Missing X-API-Key header")
        return True
"""

_S_REQUEST_LOGGER = """\
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from nestapi_framework import Injectable, NestMiddleware

logger = logging.getLogger("app.middleware")


@Injectable()
class RequestLoggerMiddleware(NestMiddleware):
    async def use(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        logger.info("%s %s", request.method, request.url.path)
        response = await call_next(request)
        return response
"""

_S_TIMING = """\
from __future__ import annotations

import time
from typing import Any

from nestapi_framework import CallHandler, ExecutionContext, Injectable, Interceptor


@Injectable()
class TimingInterceptor(Interceptor):
    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        start = time.perf_counter()
        result = await next_handler.handle()
        elapsed = (time.perf_counter() - start) * 1000
        context.get_request().state.elapsed_ms = elapsed
        return result
"""

_S_HTTP_FILTER = """\
from __future__ import annotations

from fastapi.responses import JSONResponse

from nestapi_framework import Catch, ExceptionFilter, ExecutionContext, HttpException


@Catch(HttpException)
class HttpExceptionFilter(ExceptionFilter):
    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        exc = exception if isinstance(exception, HttpException) else HttpException(500)
        return JSONResponse(
            status_code=exc.status_code,
            content={"statusCode": exc.status_code, "message": str(exc.detail)},
        )
"""

_S_USERS_SCHEMA = """\
from __future__ import annotations

from pydantic import BaseModel, Field


class CreateUserDto(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=200)


class UserOut(BaseModel):
    id: int
    name: str
    email: str
"""

_S_USERS_SERVICE = """\
from __future__ import annotations

from nestapi_framework import Injectable, NotFoundException

from .users_schema import CreateUserDto, UserOut


@Injectable()
class UsersService:
    def __init__(self) -> None:
        self._store: dict[int, UserOut] = {}
        self._next_id = 1

    def find_all(self) -> list[UserOut]:
        return list(self._store.values())

    def find_by_id(self, user_id: int) -> UserOut:
        user = self._store.get(user_id)
        if user is None:
            raise NotFoundException(f"User {user_id} not found")
        return user

    def create(self, dto: CreateUserDto) -> UserOut:
        user = UserOut(id=self._next_id, name=dto.name, email=dto.email)
        self._store[self._next_id] = user
        self._next_id += 1
        return user
"""

_S_USERS_CONTROLLER = """\
from __future__ import annotations

from nestapi_framework import Controller, Delete, Get, Post

from .users_schema import CreateUserDto, UserOut
from .users_service import UsersService


@Controller("/users", tags=["Users"])
class UsersController:
    def __init__(self, users_service: UsersService) -> None:
        self._users_service = users_service

    @Get("/")
    async def find_all(self) -> list[UserOut]:
        return self._users_service.find_all()

    @Get("/{user_id}")
    async def find_one(self, user_id: int) -> UserOut:
        return self._users_service.find_by_id(user_id)

    @Post("/", status_code=201)
    async def create(self, body: CreateUserDto) -> UserOut:
        return self._users_service.create(body)

    @Delete("/{user_id}")
    async def delete(self, user_id: int) -> dict[str, bool]:
        self._users_service.find_by_id(user_id)
        return {"deleted": True}
"""

_S_USERS_MODULE = """\
from __future__ import annotations

from nestapi_framework import Module

from .users_controller import UsersController
from .users_service import UsersService


@Module(
    controllers=[UsersController],
    providers=[UsersService],
    exports=[UsersService],
)
class UsersModule:
    pass
"""

_S_TEST_HEALTH = """\
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import fastapi_app


def test_root_redirects_or_docs_available() -> None:
    client = TestClient(fastapi_app)
    # /openapi.json should always be available
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "openapi" in r.json()


def test_users_endpoint_returns_list() -> None:
    client = TestClient(fastapi_app)
    r = client.get("/users/")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
"""


def _scaffold_files(root: Path, project: str, pascal: str, db: str) -> list[tuple[Path, str]]:
    """Return (path, content) pairs for a full new-project scaffold."""
    db_url = _DB_URL[db].format(project=project)
    env = (
        f"APP_NAME={project}\nAPP_ENV=development\nAPP_DEBUG=true\n"
        f"APP_HOST=127.0.0.1\nAPP_PORT=8000\n\n{db_url}\n\n"
        'JWT_SECRET="change-me-in-production"\n'
        "JWT_ACCESS_TOKEN_EXPIRE=30\nJWT_REFRESH_TOKEN_EXPIRE=7\n"
    )
    env_example = (
        "APP_NAME=your_project\nAPP_ENV=development\nAPP_DEBUG=true\n"
        "APP_HOST=127.0.0.1\nAPP_PORT=8000\n\n"
        + _DB_URL[db].format(project="mydb")
        + '\n\nJWT_SECRET="your-secret-here"\n'
        "JWT_ACCESS_TOKEN_EXPIRE=30\nJWT_REFRESH_TOKEN_EXPIRE=7\n"
    )
    pyproject = (
        "[build-system]\n"
        'requires = ["hatchling>=1.21.0"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[project]\n"
        f'name = "{project}"\n'
        'version = "0.1.0"\n'
        'requires-python = ">=3.11"\n'
        "dependencies = [\n"
        '    "nestapi-framework>=0.1.0",\n'
        "]\n\n"
        "[project.optional-dependencies]\n"
        'prisma = ["nestapi-framework[prisma]"]\n'
        'dev = ["pytest>=8.0.0", "pytest-asyncio>=0.23.0", "httpx>=0.27.0"]\n\n'
        "[tool.pytest.ini_options]\n"
        'asyncio_mode = "auto"\n'
    )
    readme = (
        f"# {pascal} API\n\n"
        "A NestAPI project scaffolded with `nestapi new`.\n\n"
        "## Running the development server\n\n"
        "```bash\nnestapi dev\n```\n\n"
        "## Running tests\n\n"
        "```bash\npytest\n```\n\n"
        "## Project structure\n\n"
        "- `app/` — application source code\n"
        "- `app/modules/` — feature modules\n"
        "- `app/common/` — guards, middleware, interceptors, filters, pipes\n"
        "- `prisma/` — Prisma schema\n"
        "- `tests/` — test suite\n\n"
        "## Database\n\n"
        f"This project uses **{db}**. "
        "Set `DATABASE_URL` in `.env` before running migrations.\n"
    )
    return [
        (root / "app/__init__.py", ""),
        (root / "app/main.py", _S_APP_MAIN.format(pascal=pascal)),
        (root / "app/app_module.py", _S_APP_MODULE),
        (root / "app/config/__init__.py", ""),
        (root / "app/config/settings.py", _S_SETTINGS),
        (root / "app/common/__init__.py", ""),
        (root / "app/common/guards/__init__.py", ""),
        (root / "app/common/guards/auth_guard.py", _S_AUTH_GUARD),
        (root / "app/common/middleware/__init__.py", ""),
        (root / "app/common/middleware/request_logger.py", _S_REQUEST_LOGGER),
        (root / "app/common/interceptors/__init__.py", ""),
        (root / "app/common/interceptors/timing_interceptor.py", _S_TIMING),
        (root / "app/common/filters/__init__.py", ""),
        (root / "app/common/filters/http_exception_filter.py", _S_HTTP_FILTER),
        (root / "app/common/pipes/__init__.py", ""),
        (root / "app/modules/__init__.py", ""),
        (root / "app/modules/users/__init__.py", ""),
        (root / "app/modules/users/users_schema.py", _S_USERS_SCHEMA),
        (root / "app/modules/users/users_service.py", _S_USERS_SERVICE),
        (root / "app/modules/users/users_controller.py", _S_USERS_CONTROLLER),
        (root / "app/modules/users/users_module.py", _S_USERS_MODULE),
        (root / "prisma/schema.prisma", _PRISMA_SCHEMA[db]),
        (root / "tests/__init__.py", ""),
        (root / "tests/test_health.py", _S_TEST_HEALTH),
        (root / ".env", env),
        (root / ".env.example", env_example),
        (root / ".gitignore", _GITIGNORE),
        (root / "pyproject.toml", pyproject),
        (root / "README.md", readme),
    ]


# ---------------------------------------------------------------------------
# Root callback — --version
# ---------------------------------------------------------------------------
@app.callback()
def main_callback(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-v", help="Print version and exit."),
) -> None:
    if version:
        console.print(f"nestapi-framework [cyan]{__version__}[/]")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())


# ---------------------------------------------------------------------------
# nestapi new
# ---------------------------------------------------------------------------
@app.command("new")
def new_project(
    project_name: str = typer.Argument(..., help="Project directory name."),
    directory: Path = typer.Option(Path("."), "--dir", "-d", help="Parent directory."),
    db: str | None = typer.Option(None, "--db", help="Database: sqlite|postgres|mysql"),
    skip_install: bool = typer.Option(False, "--skip-install", help="Skip install hint."),
) -> None:
    """Scaffold a new NestAPI project."""
    db_choice = db
    if db_choice is None:
        if sys.stdin.isatty():
            console.print(
                "\n[cyan]Choose a database provider:[/]\n"
                "  [bold]1[/] PostgreSQL\n"
                "  [bold]2[/] MySQL\n"
                "  [bold]3[/] SQLite [dim](default)[/]\n"
            )
            raw = typer.prompt("Enter choice [1/2/3]", default="3")
            db_choice = {"1": "postgresql", "2": "mysql", "3": "sqlite"}.get(raw.strip(), "sqlite")
        else:
            db_choice = "sqlite"

    if db_choice == "postgres":
        db_choice = "postgresql"
    if db_choice not in ("sqlite", "postgresql", "mysql"):
        _error(f"Unknown db choice '{db_choice}'. Use sqlite, postgres, or mysql.")

    project = _snake(project_name)
    pascal = _pascal(project_name)
    root = directory / project_name

    console.print(
        Panel(
            f"[bold cyan]Creating NestAPI project:[/] [green]{project_name}[/]\n"
            f"[dim]Database:[/] [yellow]{db_choice}[/]",
            title="[bold]NestAPI[/]",
            border_style="cyan",
        )
    )

    files = _scaffold_files(root, project, pascal, db_choice)
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
        console=console,
    ) as progress:
        task = progress.add_task("Generating files…", total=len(files))
        for path, content in files:
            _write_file(path, content)
            progress.advance(task)

    console.print(f"\n[bold green]✓[/] Project [cyan]{project_name}[/] created successfully!")
    if not skip_install:
        console.print(
            f"\n[dim]Next steps:[/]\n"
            f"  cd {project_name}\n"
            "  python -m venv .venv && source .venv/bin/activate\n"
            "  pip install -e '.[dev]'\n"
            "  nestapi dev\n"
        )


# ---------------------------------------------------------------------------
# nestapi generate *
# ---------------------------------------------------------------------------
@generate_app.command("module")
def generate_module(
    name: str = typer.Argument(..., help="Module name (e.g. orders)."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Base path to generate into."),
) -> None:
    """Generate a module with controller and service."""
    snake, pascal = _snake(name), _pascal(name)
    target = path / snake
    _write_file(target / "__init__.py", "")
    _write_file(target / f"{snake}_module.py", _render("module", pascal, snake))
    _write_file(target / f"{snake}_controller.py", _render("controller", pascal, snake))
    _write_file(target / f"{snake}_service.py", _render("service", pascal, snake))


@generate_app.command("controller")
def generate_controller(
    name: str = typer.Argument(..., help="Controller name."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a controller file."""
    snake, pascal = _snake(name), _pascal(name)
    _write_file(path / f"{snake}_controller.py", _render("controller", pascal, snake))


@generate_app.command("service")
def generate_service(
    name: str = typer.Argument(..., help="Service name."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a service file."""
    snake, pascal = _snake(name), _pascal(name)
    _write_file(path / f"{snake}_service.py", _render("service", pascal, snake))


@generate_app.command("guard")
def generate_guard(
    name: str = typer.Argument(..., help="Guard name."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a guard file."""
    snake, pascal = _snake(name), _pascal(name)
    _write_file(path / f"{snake}_guard.py", _render("guard", pascal, snake))


@generate_app.command("middleware")
def generate_middleware(
    name: str = typer.Argument(..., help="Middleware name."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a middleware file."""
    snake, pascal = _snake(name), _pascal(name)
    _write_file(path / f"{snake}_middleware.py", _render("middleware", pascal, snake))


@generate_app.command("interceptor")
def generate_interceptor(
    name: str = typer.Argument(..., help="Interceptor name."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate an interceptor file."""
    snake, pascal = _snake(name), _pascal(name)
    _write_file(path / f"{snake}_interceptor.py", _render("interceptor", pascal, snake))


@generate_app.command("pipe")
def generate_pipe(
    name: str = typer.Argument(..., help="Pipe name."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a pipe file."""
    snake, pascal = _snake(name), _pascal(name)
    _write_file(path / f"{snake}_pipe.py", _render("pipe", pascal, snake))


# ---------------------------------------------------------------------------
# nestapi dev
# ---------------------------------------------------------------------------
@app.command("dev")
def dev(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host."),
    port: int = typer.Option(8000, "--port", help="Bind port."),
    reload: bool = typer.Option(True, "--reload/--no-reload", help="Enable auto-reload."),
) -> None:
    """Start the development server."""
    console.print(
        Panel(
            f"[bold green]NestAPI Dev Server[/]\n\n"
            f"  [cyan]Host:[/]   {host}\n"
            f"  [cyan]Port:[/]   {port}\n"
            f"  [cyan]Reload:[/] {reload}\n\n"
            "[dim]Press Ctrl+C to stop.[/]",
            title="[bold]nestapi dev[/]",
            border_style="green",
        )
    )
    cmd = ["uvicorn", "main:fastapi_app", "--host", host, "--port", str(port)]
    if reload:
        cmd.append("--reload")
    subprocess.run(cmd)


# ---------------------------------------------------------------------------
# nestapi build
# ---------------------------------------------------------------------------
@app.command("build")
def build() -> None:
    """Build the distribution package."""
    if subprocess.run([sys.executable, "-c", "import build"], capture_output=True).returncode != 0:
        _error("'build' package not found.\n\nInstall it with:\n  pip install build")
    console.print("[cyan]Building distribution…[/]")
    subprocess.run([sys.executable, "-m", "build"])


# ---------------------------------------------------------------------------
# nestapi db *
# ---------------------------------------------------------------------------
@db_app.command("generate")
def db_generate() -> None:
    """Run: prisma generate"""
    _check_prisma()
    subprocess.run(["prisma", "generate"])


@db_app.command("migrate")
def db_migrate() -> None:
    """Run: prisma migrate dev"""
    _check_prisma()
    subprocess.run(["prisma", "migrate", "dev"])


@db_app.command("push")
def db_push() -> None:
    """Run: prisma db push"""
    _check_prisma()
    subprocess.run(["prisma", "db", "push"])


@db_app.command("studio")
def db_studio() -> None:
    """Run: prisma studio"""
    _check_prisma()
    subprocess.run(["prisma", "studio"])


if __name__ == "__main__":
    app()
