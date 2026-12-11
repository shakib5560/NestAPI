from __future__ import annotations

import asyncio
import code
import importlib
import importlib.util
import inspect
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, NoReturn

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from nestapi_framework import __version__
from nestapi_framework.cli.commands import run_management_command
from nestapi_framework.cli.prisma_schema import (
    FieldSpec,
    append_model_to_schema,
    parse_fields_spec,
    parse_prisma_models,
)
from nestapi_framework.cli.templates import (
    APP_CONTROLLER_TEMPLATE,
    APP_SERVICE_TEMPLATE,
    APP_TEMPLATE,
    APP_TEST_TEMPLATE,
    CRUD_CONTROLLER_TEMPLATE,
    CRUD_CREATE_DTO_TEMPLATE,
    CRUD_ENTITY_TEMPLATE,
    CRUD_SERVICE_TEMPLATE,
    CRUD_TEST_TEMPLATE,
    CRUD_UPDATE_DTO_TEMPLATE,
    DB_URLS,
    GITIGNORE,
    PRISMA_SCHEMAS,
    S_APP,
    S_AUTH_GUARD,
    S_COMMON_DECORATORS,
    S_COMMON_EXCEPTIONS,
    S_CONFIG_ENV,
    S_CONFIG_SETTINGS,
    S_DB_CLIENT,
    S_DB_MODULE,
    S_DB_PRISMA_SERVICE,
    S_HTTP_FILTER,
    S_MAIN,
    S_REQUEST_LOGGER,
    S_ROLES_GUARD,
    S_STRIP_PIPE,
    S_TEST_APP,
    S_TIMING,
    S_USERS_APP,
    S_USERS_CONTROLLER,
    S_USERS_CREATE_DTO,
    S_USERS_ENTITY,
    S_USERS_SERVICE,
    S_USERS_TEST,
    S_USERS_UPDATE_DTO,
    STANDALONE_TEMPLATES,
    pascal_case,
    singular_name,
    snake_case,
)

console = Console()

# ---------------------------------------------------------------------------
# Typer apps
# ---------------------------------------------------------------------------
app = typer.Typer(
    name="nestapi",
    help="NestAPI CLI — Django-inspired Apps + NestJS-inspired Architecture + FastAPI.",
    invoke_without_command=True,
    no_args_is_help=False,
)
generate_app = typer.Typer(
    name="generate",
    help="Generate NestAPI apps, resources, services, controllers, and common components.",
    no_args_is_help=True,
)
db_app = typer.Typer(name="db", help="Prisma database commands.", no_args_is_help=True)
app.add_typer(generate_app, name="generate")
app.add_typer(generate_app, name="g", hidden=True)
app.add_typer(db_app, name="db")

_VALID_SEGMENT_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------
def _validate_name(raw_name: str) -> list[str]:
    """Validate and split a component name (supports `app/component` syntax)."""
    parts = [p.strip() for p in raw_name.strip("/").split("/") if p.strip()]
    if not parts or len(parts) > 2:
        _error(
            f"Invalid name '{raw_name}'. Use 'name' (e.g. users) or 'app/name' (e.g. users/auth)."
        )
    for part in parts:
        if not _VALID_SEGMENT_RE.match(part):
            _error(
                f"Invalid identifier '{part}'. "
                "Start with a letter and use only letters, digits, '-' or '_'."
            )
    return parts


def _write_file(path: Path, content: str) -> None:
    if path.exists():
        console.print(f"[yellow]SKIP[/]    {path} (already exists)")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    console.print(f"[green]CREATE[/]  {path}")


def _error(msg: str, code: int = 1) -> NoReturn:
    console.print(Panel(f"[red]{msg}[/]", title="[red]Error[/]", border_style="red"))
    raise typer.Exit(code)


def _check_prisma() -> None:
    try:
        proc = subprocess.run(["prisma", "--version"], capture_output=True)
    except FileNotFoundError:
        _error(
            'Prisma CLI not found.\n\nInstall it with:\n  pip install "nestapi-framework[prisma]"'
        )
    if proc.returncode != 0:
        _error(
            'Prisma CLI not found.\n\nInstall it with:\n  pip install "nestapi-framework[prisma]"'
        )


def _find_project_root(start: Path | None = None) -> Path | None:
    """Return project root if `src/apps` exists in `start` (defaults to cwd)."""
    base = start or Path.cwd()
    if (base / "src" / "apps").is_dir():
        return base
    return None


def _resolve_apps_base(path: Path | None, project_root: Path | None) -> Path:
    if path is not None:
        return path
    return project_root / "src" / "apps" if project_root else Path(".")


def _auto_register_app(project_root: Path, app_snake: str, app_pascal: str) -> None:
    """Safely add `<Pascal>App` to `src/app.py`'s `app.register_apps([...])` if present."""
    app_file = project_root / "src" / "app.py"
    if not app_file.is_file():
        return
    content = app_file.read_text(encoding="utf-8")
    import_line = f"from apps.{app_snake}.app import {app_pascal}App"
    class_name = f"{app_pascal}App"

    if import_line in content and class_name in content:
        return

    updated = content
    if import_line not in updated:
        # Insert after the last `from apps.` import or before `from common.` / `def create_app`
        lines = updated.splitlines(keepends=True)
        insert_idx = None
        for idx, line in enumerate(lines):
            if line.startswith("from apps."):
                insert_idx = idx + 1
        if insert_idx is None:
            for idx, line in enumerate(lines):
                if line.startswith(("from common.", "from config.", "def create_app")):
                    insert_idx = idx
                    break
        if insert_idx is not None:
            lines.insert(insert_idx, import_line + "\n")
            updated = "".join(lines)

    pattern = re.compile(r"(app\.register_apps\(\[\s*)(.*?)(\s*\]\))", re.DOTALL)
    match = pattern.search(updated)
    if match and class_name not in match.group(2):
        body = match.group(2).rstrip()
        if body and not body.endswith(","):
            body += ","
        new_body = f"{body}\n        {class_name}," if body else f"\n        {class_name},"
        updated = updated[: match.start(2)] + new_body + updated[match.end(2) :]
        app_file.write_text(updated, encoding="utf-8")
        console.print(f"[cyan]UPDATE[/]  {app_file} (registered {class_name})")


def _scaffold_files(root: Path, project: str, pascal: str, db: str) -> list[tuple[Path, str]]:
    """Return (path, content) pairs for a full new-project scaffold."""
    db_url = DB_URLS[db].format(project=project)
    env = (
        f"APP_NAME={project}\nAPP_ENV=development\nAPP_DEBUG=true\n"
        f"APP_HOST=127.0.0.1\nAPP_PORT=8000\n\n{db_url}\n\n"
        'JWT_SECRET="change-me-in-production"\n'
        "JWT_ACCESS_TOKEN_EXPIRE=30\nJWT_REFRESH_TOKEN_EXPIRE=7\n"
    )
    env_example = (
        "APP_NAME=your_project\nAPP_ENV=development\nAPP_DEBUG=true\n"
        "APP_HOST=127.0.0.1\nAPP_PORT=8000\n\n"
        + DB_URLS[db].format(project="mydb")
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
        '    "nestapi-framework>=3.0.0",\n'
        "]\n\n"
        "[project.optional-dependencies]\n"
        'prisma = ["nestapi-framework[prisma]"]\n'
        'dev = ["pytest>=8.0.0", "pytest-asyncio>=0.23.0", "httpx>=0.27.0"]\n\n'
        "[tool.pytest.ini_options]\n"
        'asyncio_mode = "auto"\n'
        'pythonpath = ["src", "."]\n'
    )
    readme = (
        f"# {pascal} API\n\n"
        "A NestAPI project scaffolded with `nestapi new`.\n\n"
        "## Architecture\n\n"
        "- `src/main.py` — ASGI entrypoint (`fastapi_app`)\n"
        "- `src/app.py` — `NestAPI` app registration & global middleware/interceptors/filters\n"
        "- `src/apps/` — Django-inspired independent business domain apps\n"
        "- `src/common/` — NestJS-inspired reusable guards, middleware, interceptors, "
        "pipes, filters, decorators, and exceptions\n"
        "- `src/config/` — environment and configuration management\n"
        "- `src/database/` — centralized Prisma client & `DatabaseService` lifecycle\n"
        "- `prisma/schema.prisma` — Prisma schema\n"
        "- `tests/` — integration test suite\n\n"
        "## Running the development server\n\n"
        "```bash\nnestapi dev\n```\n\n"
        "## Generating apps and CRUD resources\n\n"
        "```bash\n"
        "nestapi g app orders\n"
        "nestapi g service users/auth\n"
        "nestapi g resource products --crud\n"
        "```\n\n"
        "## Running tests\n\n"
        "```bash\npytest\n```\n\n"
        "## Database\n\n"
        f"This project is configured for **{db}**. "
        "Set `DATABASE_URL` in `.env`, install `nestapi-framework[prisma]`, "
        "and run `nestapi db generate && nestapi db push`.\n"
    )
    return [
        (root / "src/__init__.py", ""),
        (root / "src/main.py", S_MAIN),
        (root / "src/app.py", S_APP.format(pascal=pascal)),
        (root / "src/config/__init__.py", ""),
        (root / "src/config/environment.py", S_CONFIG_ENV.format(project=project)),
        (root / "src/config/settings.py", S_CONFIG_SETTINGS),
        (root / "src/database/__init__.py", ""),
        (root / "src/database/prisma_client.py", S_DB_CLIENT),
        (root / "src/database/prisma_service.py", S_DB_PRISMA_SERVICE),
        (root / "src/database/database.py", S_DB_MODULE),
        (root / "src/common/__init__.py", ""),
        (root / "src/common/guards/__init__.py", ""),
        (root / "src/common/guards/auth_guard.py", S_AUTH_GUARD),
        (root / "src/common/guards/roles_guard.py", S_ROLES_GUARD),
        (root / "src/common/middleware/__init__.py", ""),
        (root / "src/common/middleware/request_logger.py", S_REQUEST_LOGGER),
        (root / "src/common/interceptors/__init__.py", ""),
        (root / "src/common/interceptors/timing_interceptor.py", S_TIMING),
        (root / "src/common/pipes/__init__.py", ""),
        (root / "src/common/pipes/strip_whitespace_pipe.py", S_STRIP_PIPE),
        (root / "src/common/filters/__init__.py", ""),
        (root / "src/common/filters/http_exception_filter.py", S_HTTP_FILTER),
        (root / "src/common/decorators/__init__.py", S_COMMON_DECORATORS),
        (root / "src/common/exceptions/__init__.py", S_COMMON_EXCEPTIONS),
        (root / "src/apps/__init__.py", ""),
        (root / "src/apps/users/__init__.py", ""),
        (root / "src/apps/users/app.py", S_USERS_APP),
        (root / "src/apps/users/controller.py", S_USERS_CONTROLLER),
        (root / "src/apps/users/service.py", S_USERS_SERVICE),
        (root / "src/apps/users/dto/__init__.py", ""),
        (root / "src/apps/users/dto/create_user.py", S_USERS_CREATE_DTO),
        (root / "src/apps/users/dto/update_user.py", S_USERS_UPDATE_DTO),
        (root / "src/apps/users/entities/__init__.py", ""),
        (root / "src/apps/users/entities/user.py", S_USERS_ENTITY),
        (root / "src/apps/users/tests/__init__.py", ""),
        (root / "src/apps/users/tests/test_users.py", S_USERS_TEST),
        (root / "prisma/schema.prisma", PRISMA_SCHEMAS[db]),
        (root / "tests/__init__.py", ""),
        (root / "tests/test_app.py", S_TEST_APP),
        (root / ".env", env),
        (root / ".env.example", env_example),
        (root / ".gitignore", GITIGNORE),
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

    project = snake_case(project_name)
    pascal = pascal_case(project_name)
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
@generate_app.command("app")
def generate_app_cmd(
    name: str = typer.Argument(..., help="Domain app name (e.g. users, products, orders)."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Base apps directory."),
) -> None:
    """Generate a Django-inspired domain app under `src/apps/<name>/`."""
    parts = _validate_name(name)
    if len(parts) != 1:
        _error("App name must be a single segment (e.g. users, products).")

    snake, pascal = snake_case(parts[0]), pascal_case(parts[0])
    project_root = _find_project_root()
    base_dir = _resolve_apps_base(path, project_root)
    target = base_dir / snake

    _write_file(target / "__init__.py", "")
    _write_file(target / "app.py", APP_TEMPLATE.format(Pascal=pascal, snake=snake))
    _write_file(
        target / "controller.py", APP_CONTROLLER_TEMPLATE.format(Pascal=pascal, snake=snake)
    )
    _write_file(target / "service.py", APP_SERVICE_TEMPLATE.format(Pascal=pascal, snake=snake))
    _write_file(target / "dto" / "__init__.py", "")
    _write_file(target / "entities" / "__init__.py", "")
    _write_file(target / "tests" / "__init__.py", "")
    _write_file(
        target / "tests" / f"test_{snake}.py",
        APP_TEST_TEMPLATE.format(Pascal=pascal, snake=snake),
    )

    if path is None and project_root is not None:
        _auto_register_app(project_root, snake, pascal)

    console.print(f"[bold green]✓[/] App [cyan]{snake}[/] generated at [dim]{target}[/]")


def _render_custom_dtos(
    singular_pascal: str,
    singular: str,
    fields: list[FieldSpec],
) -> tuple[str, str, str]:
    """Render CreateDTO, UpdateDTO, and Entity files tailored to `fields`."""
    needs_dt = any(f.py_type == "datetime" for f in fields)
    needs_any = any("Any" in f.py_type for f in fields)
    extra_imports = []
    if needs_dt:
        extra_imports.append("from datetime import datetime")
    if needs_any:
        extra_imports.append("from typing import Any")
    imp_block = ("\n".join(extra_imports) + "\n\n") if extra_imports else ""

    create_lines: list[str] = []
    update_lines: list[str] = []
    entity_lines: list[str] = ["    id: int"]

    for f in fields:
        if f.name in {"id", "created_at", "updated_at", "createdAt", "updatedAt"}:
            continue
        if f.optional:
            create_lines.append(f"    {f.name}: {f.py_type} | None = None")
            entity_lines.append(f"    {f.name}: {f.py_type} | None = None")
        else:
            create_lines.append(f"    {f.name}: {f.py_type}")
            entity_lines.append(f"    {f.name}: {f.py_type}")
        update_lines.append(f"    {f.name}: {f.py_type} | None = None")

    if not create_lines:
        create_lines = ["    name: str = Field(..., min_length=1, max_length=120)"]
        update_lines = ["    name: str | None = Field(default=None, min_length=1, max_length=120)"]
        entity_lines.append("    name: str")

    create_src = (
        "from __future__ import annotations\n\n"
        f"{imp_block}"
        "from pydantic import BaseModel, Field\n\n\n"
        f"class Create{singular_pascal}Dto(BaseModel):\n"
        f'    """Request payload for creating a {singular}."""\n\n' + "\n".join(create_lines) + "\n"
    )
    update_src = (
        "from __future__ import annotations\n\n"
        f"{imp_block}"
        "from pydantic import BaseModel, Field\n\n\n"
        f"class Update{singular_pascal}Dto(BaseModel):\n"
        f'    """Request payload for partially updating a {singular}."""\n\n'
        + "\n".join(update_lines)
        + "\n"
    )
    entity_src = (
        "from __future__ import annotations\n\n"
        "from datetime import datetime, timezone\n"
        + ("from typing import Any\n" if needs_any else "")
        + "\nfrom pydantic import BaseModel, Field\n\n\n"
        f"class {singular_pascal}(BaseModel):\n"
        f'    """Domain entity and response schema for {singular}."""\n\n'
        + "\n".join(entity_lines)
        + "\n    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))\n"
        "    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))\n"
    )
    return create_src, update_src, entity_src


@generate_app.command("resource")
def generate_resource(
    name: str = typer.Argument(..., help="Resource app name (e.g. products, orders)."),
    crud: bool = typer.Option(True, "--crud/--no-crud", help="Generate full CRUD endpoints."),
    fields: str | None = typer.Option(
        None,
        "--fields",
        "-f",
        help="Optional field specs, e.g. 'title:str price:float published:bool'.",
    ),
    sync_prisma: bool = typer.Option(
        True,
        "--sync-prisma/--no-sync-prisma",
        help="Append generated model to prisma/schema.prisma if present.",
    ),
    path: Path | None = typer.Option(None, "--path", "-p", help="Base apps directory."),
) -> None:
    """Generate a domain app resource, optionally with full async CRUD and Prisma schema sync."""
    parts = _validate_name(name)
    if len(parts) != 1:
        _error("Resource name must be a single segment (e.g. products, orders).")

    snake = snake_case(parts[0])
    pascal = pascal_case(parts[0])
    singular = singular_name(snake)
    singular_pascal = pascal_case(singular)

    project_root = _find_project_root()
    base_dir = _resolve_apps_base(path, project_root)
    target = base_dir / snake
    parsed_fields = parse_fields_spec(fields) if fields else []

    if not crud:
        _write_file(target / "__init__.py", "")
        _write_file(target / "app.py", APP_TEMPLATE.format(Pascal=pascal, snake=snake))
        _write_file(
            target / "controller.py", APP_CONTROLLER_TEMPLATE.format(Pascal=pascal, snake=snake)
        )
        _write_file(target / "service.py", APP_SERVICE_TEMPLATE.format(Pascal=pascal, snake=snake))
        _write_file(target / "dto" / "__init__.py", "")
        _write_file(target / "entities" / "__init__.py", "")
        _write_file(target / "tests" / "__init__.py", "")
        _write_file(
            target / "tests" / f"test_{snake}.py",
            APP_TEST_TEMPLATE.format(Pascal=pascal, snake=snake),
        )
    else:
        fmt = {
            "Pascal": pascal,
            "snake": snake,
            "singular": singular,
            "SingularPascal": singular_pascal,
        }
        if parsed_fields:
            create_dto_src, update_dto_src, entity_src = _render_custom_dtos(
                singular_pascal, singular, parsed_fields
            )
        else:
            create_dto_src = CRUD_CREATE_DTO_TEMPLATE.format(**fmt)
            update_dto_src = CRUD_UPDATE_DTO_TEMPLATE.format(**fmt)
            entity_src = CRUD_ENTITY_TEMPLATE.format(**fmt)

        _write_file(target / "__init__.py", "")
        _write_file(target / "app.py", APP_TEMPLATE.format(**fmt))
        _write_file(target / "controller.py", CRUD_CONTROLLER_TEMPLATE.format(**fmt))
        _write_file(target / "service.py", CRUD_SERVICE_TEMPLATE.format(**fmt))
        _write_file(target / "dto" / "__init__.py", "")
        _write_file(target / "dto" / f"create_{singular}.py", create_dto_src)
        _write_file(target / "dto" / f"update_{singular}.py", update_dto_src)
        _write_file(target / "entities" / "__init__.py", "")
        _write_file(target / "entities" / f"{singular}.py", entity_src)
        _write_file(target / "tests" / "__init__.py", "")
        _write_file(
            target / "tests" / f"test_{snake}.py",
            CRUD_TEST_TEMPLATE.format(**fmt),
        )

    if sync_prisma and project_root is not None:
        schema_path = project_root / "prisma" / "schema.prisma"
        if append_model_to_schema(schema_path, singular_pascal, parsed_fields):
            console.print(f"[cyan]UPDATE[/]  {schema_path} (added model {singular_pascal})")

    if path is None and project_root is not None:
        _auto_register_app(project_root, snake, pascal)

    console.print(f"[bold green]✓[/] Resource [cyan]{snake}[/] generated at [dim]{target}[/]")


@generate_app.command("from-schema")
def generate_from_schema(
    schema: Path = typer.Option(
        Path("prisma/schema.prisma"),
        "--schema",
        "-s",
        help="Path to prisma/schema.prisma.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        "-m",
        help="Generate only a single model by name (default: all models).",
    ),
    path: Path | None = typer.Option(None, "--path", "-p", help="Base apps directory."),
) -> None:
    """Scaffold complete NestAPI CRUD apps directly from `prisma/schema.prisma` models."""
    if not schema.is_file():
        _error(f"Prisma schema file not found at '{schema}'.")

    models = parse_prisma_models(schema.read_text(encoding="utf-8"))
    if model:
        models = [m for m in models if m.name.lower() == model.lower()]
        if not models:
            _error(f"Model '{model}' not found in '{schema}'.")

    project_root = _find_project_root()
    base_dir = _resolve_apps_base(path, project_root)

    for m_spec in models:
        singular = snake_case(m_spec.name)
        plural = singular if singular.endswith("s") else f"{singular}s"
        pascal = pascal_case(plural)
        singular_pascal = m_spec.name
        target = base_dir / plural

        fmt = {
            "Pascal": pascal,
            "snake": plural,
            "singular": singular,
            "SingularPascal": singular_pascal,
        }
        create_src, update_src, entity_src = _render_custom_dtos(
            singular_pascal, singular, list(m_spec.fields)
        )
        _write_file(target / "__init__.py", "")
        _write_file(target / "app.py", APP_TEMPLATE.format(**fmt))
        _write_file(target / "controller.py", CRUD_CONTROLLER_TEMPLATE.format(**fmt))
        _write_file(target / "service.py", CRUD_SERVICE_TEMPLATE.format(**fmt))
        _write_file(target / "dto" / "__init__.py", "")
        _write_file(target / "dto" / f"create_{singular}.py", create_src)
        _write_file(target / "dto" / f"update_{singular}.py", update_src)
        _write_file(target / "entities" / "__init__.py", "")
        _write_file(target / "entities" / f"{singular}.py", entity_src)
        _write_file(target / "tests" / "__init__.py", "")
        _write_file(target / "tests" / f"test_{plural}.py", CRUD_TEST_TEMPLATE.format(**fmt))

        if path is None and project_root is not None:
            _auto_register_app(project_root, plural, pascal)

    console.print(f"[bold green]✓[/] Generated {len(models)} app(s) from [cyan]{schema}[/]")


@generate_app.command("module")
def generate_module(
    name: str = typer.Argument(..., help="Module name (e.g. orders)."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Base path to generate into."),
) -> None:
    """Generate a NestJS-style module with controller and service."""
    parts = _validate_name(name)
    snake, pascal = snake_case(parts[-1]), pascal_case(parts[-1])
    target = path / snake
    _write_file(target / "__init__.py", "")
    _write_file(
        target / f"{snake}_module.py",
        STANDALONE_TEMPLATES["module"].format(Pascal=pascal, snake=snake),
    )
    _write_file(
        target / f"{snake}_controller.py",
        STANDALONE_TEMPLATES["controller"].format(
            Pascal=pascal,
            snake=snake,
            service_import=f"{snake}_service",
            ServicePascal=pascal,
        ),
    )
    _write_file(
        target / f"{snake}_service.py",
        STANDALONE_TEMPLATES["service"].format(Pascal=pascal, snake=snake),
    )


@generate_app.command("controller")
def generate_controller(
    name: str = typer.Argument(..., help="Controller name (e.g. products or users/profile)."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a controller file."""
    parts = _validate_name(name)
    project_root = _find_project_root()

    if len(parts) == 2:
        app_snake = snake_case(parts[0])
        ctrl_snake, ctrl_pascal = snake_case(parts[1]), pascal_case(parts[1])
        base = _resolve_apps_base(path, project_root)
        target_dir = base / app_snake
        _write_file(target_dir / "__init__.py", "")
        _write_file(
            target_dir / f"{ctrl_snake}_controller.py",
            STANDALONE_TEMPLATES["controller"].format(
                Pascal=ctrl_pascal,
                snake=ctrl_snake,
                service_import=f"{ctrl_snake}_service",
                ServicePascal=ctrl_pascal,
            ),
        )
        return

    snake, pascal = snake_case(parts[0]), pascal_case(parts[0])
    if path is not None:
        _write_file(
            path / f"{snake}_controller.py",
            STANDALONE_TEMPLATES["controller"].format(
                Pascal=pascal,
                snake=snake,
                service_import=f"{snake}_service",
                ServicePascal=pascal,
            ),
        )
    elif project_root is not None:
        app_dir = project_root / "src" / "apps" / snake
        _write_file(app_dir / "__init__.py", "")
        _write_file(
            app_dir / "controller.py",
            STANDALONE_TEMPLATES["controller"].format(
                Pascal=pascal,
                snake=snake,
                service_import="service",
                ServicePascal=pascal,
            ),
        )
    else:
        _write_file(
            Path(".") / f"{snake}_controller.py",
            STANDALONE_TEMPLATES["controller"].format(
                Pascal=pascal,
                snake=snake,
                service_import=f"{snake}_service",
                ServicePascal=pascal,
            ),
        )


@generate_app.command("service")
def generate_service(
    name: str = typer.Argument(..., help="Service name (e.g. users or users/auth)."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate an injectable service file."""
    parts = _validate_name(name)
    project_root = _find_project_root()

    if len(parts) == 2:
        app_snake = snake_case(parts[0])
        svc_snake, svc_pascal = snake_case(parts[1]), pascal_case(parts[1])
        base = _resolve_apps_base(path, project_root)
        target_dir = base / app_snake
        _write_file(target_dir / "__init__.py", "")
        _write_file(
            target_dir / f"{svc_snake}_service.py",
            STANDALONE_TEMPLATES["service"].format(Pascal=svc_pascal, snake=svc_snake),
        )
        return

    snake, pascal = snake_case(parts[0]), pascal_case(parts[0])
    if path is not None:
        _write_file(
            path / f"{snake}_service.py",
            STANDALONE_TEMPLATES["service"].format(Pascal=pascal, snake=snake),
        )
    elif project_root is not None:
        app_dir = project_root / "src" / "apps" / snake
        _write_file(app_dir / "__init__.py", "")
        _write_file(
            app_dir / "service.py",
            STANDALONE_TEMPLATES["service"].format(Pascal=pascal, snake=snake),
        )
    else:
        _write_file(
            Path(".") / f"{snake}_service.py",
            STANDALONE_TEMPLATES["service"].format(Pascal=pascal, snake=snake),
        )


def _generate_common_component(
    kind: str,
    folder: str,
    name: str,
    path: Path | None,
) -> None:
    parts = _validate_name(name)
    snake, pascal = snake_case(parts[-1]), pascal_case(parts[-1])
    project_root = _find_project_root()
    if path is not None:
        target_dir = path
    elif project_root is not None:
        target_dir = project_root / "src" / "common" / folder
    else:
        target_dir = Path(".")
    _write_file(
        target_dir / f"{snake}_{kind}.py",
        STANDALONE_TEMPLATES[kind].format(Pascal=pascal, snake=snake),
    )


@generate_app.command("guard")
def generate_guard(
    name: str = typer.Argument(..., help="Guard name."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a guard file."""
    _generate_common_component("guard", "guards", name, path)


@generate_app.command("middleware")
def generate_middleware(
    name: str = typer.Argument(..., help="Middleware name."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a middleware file."""
    _generate_common_component("middleware", "middleware", name, path)


@generate_app.command("interceptor")
def generate_interceptor(
    name: str = typer.Argument(..., help="Interceptor name."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate an interceptor file."""
    _generate_common_component("interceptor", "interceptors", name, path)


@generate_app.command("pipe")
def generate_pipe(
    name: str = typer.Argument(..., help="Pipe name."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate a pipe file."""
    _generate_common_component("pipe", "pipes", name, path)


@generate_app.command("filter")
def generate_filter(
    name: str = typer.Argument(..., help="Exception filter name."),
    path: Path | None = typer.Option(None, "--path", "-p", help="Directory to generate into."),
) -> None:
    """Generate an exception filter file."""
    _generate_common_component("filter", "filters", name, path)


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
    if Path("src/main.py").is_file():
        target = "main:fastapi_app"
        extra_args = ["--app-dir", "src"]
    elif Path("app/main.py").is_file():
        target = "app.main:fastapi_app"
        extra_args = []
    else:
        target = "main:fastapi_app"
        extra_args = []

    console.print(
        Panel(
            f"[bold green]NestAPI Dev Server[/]\n\n"
            f"  [cyan]Target:[/] {target}\n"
            f"  [cyan]Host:[/]   {host}\n"
            f"  [cyan]Port:[/]   {port}\n"
            f"  [cyan]Reload:[/] {reload}\n\n"
            "[dim]Press Ctrl+C to stop.[/]",
            title="[bold]nestapi dev[/]",
            border_style="green",
        )
    )
    cmd = ["uvicorn", target, *extra_args, "--host", host, "--port", str(port)]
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


def _load_project_nest_app(target: str = "main:nest_app") -> Any:
    """Import the project's `NestAPI` or `Application` object (adding `src/` to `sys.path`)."""
    cwd = Path.cwd()
    src_dir = cwd / "src"
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
    if str(cwd) not in sys.path:
        sys.path.insert(0, str(cwd))

    mod_name, _, attr_name = target.partition(":")
    attr_name = attr_name or "nest_app"
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:
        _error(f"Could not import '{mod_name}': {exc}")
    obj = getattr(mod, attr_name, None)
    if obj is None:
        _error(f"Module '{mod_name}' does not expose '{attr_name}'.")
    return obj


@db_app.command("seed")
def db_seed(
    file: Path = typer.Option(Path("prisma/seed.py"), "--file", "-f", help="Seed script path."),
    target: str = typer.Option("main:nest_app", "--target", help="NestAPI app target."),
) -> None:
    """Run a database seed script (`async def seed(app)` or `main()`) inside the DI container."""
    seed_path = file if file.is_file() else Path("src/database/seed.py")
    if not seed_path.is_file():
        _error(f"Seed file not found at '{file}' or 'src/database/seed.py'.")

    nest_obj = _load_project_nest_app(target)
    built = nest_obj.build() if hasattr(nest_obj, "build") else nest_obj

    async def _run_seed() -> None:
        spec_mod = importlib.util.spec_from_file_location("_nestapi_seed", seed_path)
        if spec_mod is None or spec_mod.loader is None:
            _error(f"Unable to load seed module from '{seed_path}'.")
        mod = importlib.util.module_from_spec(spec_mod)
        spec_mod.loader.exec_module(mod)
        fn = getattr(mod, "seed", None) or getattr(mod, "main", None)
        if not callable(fn):
            _error(f"Seed file '{seed_path}' must define `seed(app)` or `main(app)`.")

        fapp = built.get_fastapi_instance()
        async with fapp.router.lifespan_context(fapp):
            sig = inspect.signature(fn)
            raw = fn(built) if len(sig.parameters) >= 1 else fn()
            if inspect.isawaitable(raw):
                await raw

    asyncio.run(_run_seed())
    console.print(f"[bold green]✓[/] Database seeded successfully from [cyan]{seed_path}[/]")


# ---------------------------------------------------------------------------
# nestapi routes / doctor / run / shell
# ---------------------------------------------------------------------------
@app.command("routes")
def list_routes(
    target: str = typer.Option("main:nest_app", "--target", "-t", help="NestAPI app target."),
) -> None:
    """Display all registered HTTP, SSE, and WebSocket routes in a formatted table."""
    nest_obj = _load_project_nest_app(target)
    built = nest_obj.build() if hasattr(nest_obj, "build") else nest_obj

    table = Table(title="NestAPI Registered Routes", show_lines=False)
    table.add_column("Protocol", style="magenta", no_wrap=True)
    table.add_column("Methods", style="cyan", no_wrap=True)
    table.add_column("Path", style="green")
    table.add_column("Handler", style="yellow")
    table.add_column("Guards", style="dim")

    for r in built.registered_routes:
        table.add_row(
            r.protocol,
            ",".join(r.methods),
            r.path,
            f"{r.controller}.{r.handler}",
            ", ".join(r.guards) if r.guards else ("@Public" if r.is_public else "-"),
        )
    console.print(table)


@app.command("doctor")
def doctor() -> None:
    """Inspect project health: Python version, .env, Prisma schema, and module graph."""
    table = Table(title="NestAPI Project Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Details", style="dim")

    py_ok = sys.version_info >= (3, 11)
    table.add_row(
        "Python >= 3.11",
        "[green]OK[/]" if py_ok else "[red]FAIL[/]",
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    )
    table.add_row("NestAPI Version", "[green]OK[/]", __version__)

    env_exists = Path(".env").is_file()
    table.add_row(
        ".env File",
        "[green]OK[/]" if env_exists else "[yellow]WARN[/]",
        ".env found" if env_exists else "Missing .env (using process environment)",
    )

    schema_path = Path("prisma/schema.prisma")
    if schema_path.is_file():
        models = parse_prisma_models(schema_path.read_text(encoding="utf-8"))
        table.add_row(
            "Prisma Schema",
            "[green]OK[/]",
            f"{len(models)} model(s): {', '.join(m.name for m in models) or 'none'}",
        )
    else:
        table.add_row("Prisma Schema", "[yellow]WARN[/]", "prisma/schema.prisma not found")

    src_app = Path("src/app.py")
    if src_app.is_file():
        table.add_row("App Layout", "[green]OK[/]", "src/app.py detected")
    else:
        table.add_row("App Layout", "[yellow]WARN[/]", "src/app.py not found in cwd")

    console.print(table)


@app.command("run")
def run_command_cli(
    command_name: str = typer.Argument(..., help="Registered @Command name."),
    args: list[str] = typer.Argument(None, help="Positional arguments passed to the command."),
    target: str = typer.Option("main:nest_app", "--target", "-t", help="NestAPI app target."),
) -> None:
    """Execute a DI-managed `@Command` inside the project's NestAPI container."""
    nest_obj = _load_project_nest_app(target)
    try:
        asyncio.run(run_management_command(command_name, nest_obj, args=args or ()))
    except Exception as exc:
        _error(str(exc))


@app.command("shell")
def interactive_shell(
    target: str = typer.Option("main:nest_app", "--target", "-t", help="NestAPI app target."),
    eval_code: str | None = typer.Option(
        None, "--eval", "-c", help="Execute a Python snippet with `app` pre-loaded and exit."
    ),
) -> None:
    """Boot the NestAPI DI container and open an interactive Python shell (like Django shell)."""
    nest_obj = _load_project_nest_app(target)
    built = nest_obj.build() if hasattr(nest_obj, "build") else nest_obj
    local_ns: dict[str, Any] = {
        "nest_app": nest_obj,
        "app": built,
        "container": built.container,
        "fastapi_app": built.get_fastapi_instance(),
    }
    if eval_code is not None:
        exec(eval_code, local_ns)  # noqa: S102
        return
    banner = (
        f"NestAPI v{__version__} Interactive Shell\n"
        "Available globals: app, nest_app, container, fastapi_app"
    )
    code.interact(banner=banner, local=local_ns)


if __name__ == "__main__":
    app()
