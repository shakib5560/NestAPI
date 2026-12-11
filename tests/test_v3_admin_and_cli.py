"""Tests for NestAPI v3.0 Milestone 6: Admin Studio, @Command, Prisma Schema Sync & Next-Gen CLI."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from typer.testing import CliRunner

from nestapi_framework import (
    AdminModule,
    AdminResource,
    ApiKeyAuthGuard,
    AppFactory,
    BaseCommand,
    Command,
    DevFallbackPrismaClient,
    Injectable,
    ModelAdmin,
    Module,
    PrismaModule,
    PrismaService,
    run_management_command,
)
from nestapi_framework.cli.main import app as cli_app
from nestapi_framework.cli.prisma_schema import (
    append_model_to_schema,
    parse_fields_spec,
    parse_prisma_models,
)

runner = CliRunner()


def test_admin_module_studio_ui_crud_search_and_guard() -> None:
    class ArticleSchema(BaseModel):
        id: int
        title: str
        author: str

    @AdminResource(
        model="article",
        schema=ArticleSchema,
        label="Articles",
        search_fields=("title", "author"),
    )
    class ArticleAdmin(ModelAdmin):
        pass

    @Module(
        imports=[
            PrismaModule.for_root(client_factory=lambda: DevFallbackPrismaClient()),
            AdminModule.for_root(
                "/admin",
                resources=[ArticleAdmin],
                auth_guard=ApiKeyAuthGuard("admin-secret"),
                title="Blog Admin",
            ),
        ]
    )
    class AdminAppMod:
        pass

    app = AppFactory.create(AdminAppMod)
    hdrs = {"X-API-Key": "admin-secret"}

    with TestClient(app.get_fastapi_instance()) as client:
        # Guard blocks unauthenticated admin access
        assert client.get("/admin/api/models").status_code == 401

        # Studio SPA HTML renders
        ui = client.get("/admin/", headers=hdrs)
        assert ui.status_code == 200
        assert "Blog Admin" in ui.text

        # Model metadata introspection
        models_resp = client.get("/admin/api/models", headers=hdrs).json()
        assert len(models_resp["models"]) == 1
        assert models_resp["models"][0]["model"] == "article"
        field_names = [f["name"] for f in models_resp["models"][0]["fields"]]
        assert field_names == ["id", "title", "author"]

        # Create, search, update, delete via Admin REST API
        c1 = client.post(
            "/admin/api/article",
            json={"title": "NestAPI v3 Launch", "author": "Shakib"},
            headers=hdrs,
        )
        assert c1.status_code == 201
        aid = c1.json()["id"]

        client.post(
            "/admin/api/article",
            json={"title": "FastAPI Speed Guide", "author": "Ada"},
            headers=hdrs,
        )

        searched = client.get("/admin/api/article?search=nestapi", headers=hdrs).json()
        assert searched["total"] == 1
        assert searched["items"][0]["id"] == aid

        patched = client.patch(
            f"/admin/api/article/{aid}",
            json={"title": "NestAPI v3.0 Released"},
            headers=hdrs,
        )
        assert patched.status_code == 200
        assert patched.json()["title"] == "NestAPI v3.0 Released"

        deleted = client.delete(f"/admin/api/article/{aid}", headers=hdrs)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get(f"/admin/api/article/{aid}", headers=hdrs).status_code == 404


@pytest.mark.asyncio
async def test_management_command_executes_with_full_di() -> None:
    @Injectable()
    @Command("users:seed-admin", help="Seed initial admin user")
    class SeedAdminCommand(BaseCommand):
        def __init__(self, prisma: PrismaService) -> None:
            self._prisma = prisma

        async def run(self, *args: str, **options: Any) -> dict[str, Any]:
            email = args[0] if args else "admin@nestapi.io"
            rec: dict[str, Any] = await self._prisma.active_client.user.create(
                data={"email": email, "role": "admin"}
            )
            return rec

    @Module(
        imports=[PrismaModule.for_root(client_factory=lambda: DevFallbackPrismaClient())],
        providers=[SeedAdminCommand],
    )
    class CmdMod:
        pass

    app = AppFactory.create(CmdMod)
    created = await run_management_command(
        "users:seed-admin",
        app,
        args=("root@nestapi.io",),
    )
    assert created["email"] == "root@nestapi.io"
    assert created["role"] == "admin"


def test_prisma_schema_parser_and_bidirectional_cli_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Scaffold v3 project
    res = runner.invoke(
        cli_app,
        ["new", "v3-demo", "--dir", str(tmp_path), "--db", "sqlite", "--skip-install"],
    )
    assert res.exit_code == 0, res.output
    root = tmp_path / "v3-demo"
    monkeypatch.chdir(root)

    # 2. Generate resource with --fields and verify prisma/schema.prisma sync
    res_g = runner.invoke(
        cli_app,
        [
            "g",
            "resource",
            "orders",
            "--crud",
            "--fields",
            "title:str total:float paid:bool notes:str?",
        ],
    )
    assert res_g.exit_code == 0, res_g.output
    schema_text = (root / "prisma" / "schema.prisma").read_text(encoding="utf-8")
    assert "model Order {" in schema_text
    assert "Float" in schema_text
    assert "Boolean" in schema_text

    create_dto = (root / "src" / "apps" / "orders" / "dto" / "create_order.py").read_text()
    assert "total: float" in create_dto
    assert "notes: str | None = None" in create_dto

    # 3. Append a fresh Invoice model to prisma/schema.prisma and run `nestapi g from-schema`
    append_model_to_schema(
        root / "prisma" / "schema.prisma",
        "Invoice",
        parse_fields_spec("code:str amount:float"),
    )
    parsed = parse_prisma_models((root / "prisma" / "schema.prisma").read_text())
    assert {m.name for m in parsed} >= {"User", "Order", "Invoice"}

    res_fs = runner.invoke(cli_app, ["g", "from-schema", "--model", "Invoice"])
    assert res_fs.exit_code == 0, res_fs.output
    assert (root / "src" / "apps" / "invoices" / "app.py").exists()
    assert (root / "src" / "apps" / "invoices" / "dto" / "create_invoice.py").exists()

    # Clear cached modules before running project-introspecting CLI commands
    for mod_name in list(sys.modules):
        if mod_name in ("main", "app") or mod_name.startswith(
            ("apps", "common", "config", "database")
        ):
            del sys.modules[mod_name]

    # 4. `nestapi doctor`, `nestapi routes`, `nestapi shell --eval`, `nestapi db seed`
    import nestapi_framework

    res_doc = runner.invoke(cli_app, ["doctor"])
    assert res_doc.exit_code == 0, res_doc.output
    assert nestapi_framework.__version__ in res_doc.output

    res_routes = runner.invoke(cli_app, ["routes"])
    assert res_routes.exit_code == 0, res_routes.output
    assert "/users" in res_routes.output
    assert "/orders" in res_routes.output
    assert "/invoices" in res_routes.output

    res_shell = runner.invoke(
        cli_app,
        [
            "shell",
            "--eval",
            "from nestapi_framework import PrismaService; "
            "print('PRISMA_OK', isinstance(app.resolve(PrismaService), PrismaService))",
        ],
    )
    assert res_shell.exit_code == 0, res_shell.output
    assert "PRISMA_OK True" in res_shell.output

    # 5. `nestapi db seed`
    seed_file = root / "prisma" / "seed.py"
    seed_file.write_text(
        "from nestapi_framework import PrismaService\n\n"
        "async def seed(app):\n"
        "    prisma = app.resolve(PrismaService)\n"
        "    await prisma.active_client.user.create("
        "data={'name': 'Seeded', 'email': 'seed@nestapi.io'})\n",
        encoding="utf-8",
    )
    res_seed = runner.invoke(cli_app, ["db", "seed"])
    assert res_seed.exit_code == 0, res_seed.output
    assert "seeded successfully" in res_seed.output
