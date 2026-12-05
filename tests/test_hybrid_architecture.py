"""Tests for the Django + NestJS hybrid architecture, pipes, decorators, and CLI generators."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from nestapi_framework import (
    App,
    ArgumentMetadata,
    CanActivate,
    Controller,
    ExecutionContext,
    ForbiddenException,
    Get,
    Injectable,
    NestAPI,
    NestAPIException,
    PipeTransform,
    Post,
    Public,
    Roles,
    UseGuards,
    UsePipes,
    get_roles,
    is_public,
)
from nestapi_framework.cli.main import app as cli_app

runner = CliRunner()


# ---------------------------------------------------------------------------
# NestAPI & @App registration tests
# ---------------------------------------------------------------------------


@Injectable()
class BillingService:
    def total(self) -> int:
        return 42


@Controller("/billing")
class BillingController:
    def __init__(self, svc: BillingService) -> None:
        self._svc = svc

    @Get("/")
    async def get_total(self) -> dict[str, int]:
        return {"total": self._svc.total()}


@App(
    name="billing",
    controllers=[BillingController],
    providers=[BillingService],
    exports=[BillingService],
)
class BillingApp:
    pass


def test_nestapi_register_apps_and_di() -> None:
    nest_app = NestAPI(title="Hybrid Test")
    nest_app.register_apps([BillingApp])

    assert nest_app.resolve(BillingService).total() == 42

    with TestClient(nest_app.get_fastapi_instance()) as client:
        resp = client.get("/billing/")
        assert resp.status_code == 200
        assert resp.json() == {"total": 42}


def test_nestapi_duplicate_app_protection() -> None:
    @App(name="orders")
    class OrdersApp:
        pass

    @App(name="orders")
    class DuplicateNameOrdersApp:
        pass

    nest_app = NestAPI()
    nest_app.register_app(OrdersApp)

    with pytest.raises(NestAPIException, match="Duplicate app registration"):
        nest_app.register_app(OrdersApp)

    with pytest.raises(NestAPIException, match="Duplicate app name"):
        nest_app.register_app(DuplicateNameOrdersApp)


# ---------------------------------------------------------------------------
# Pipes & Custom Decorators (@Public, @Roles, @UsePipes)
# ---------------------------------------------------------------------------


def test_use_pipes_transforms_arguments() -> None:
    class StripPipe(PipeTransform):
        async def transform(self, value: Any, metadata: ArgumentMetadata) -> Any:
            if isinstance(value, str):
                return value.strip().upper()
            return value

    @Controller("/items")
    class ItemsController:
        @Post("/echo")
        @UsePipes(StripPipe)
        async def echo(self, name: str) -> dict[str, str]:
            return {"name": name}

    @App(name="items", controllers=[ItemsController])
    class ItemsApp:
        pass

    nest_app = NestAPI().register_apps([ItemsApp])
    with TestClient(nest_app.get_fastapi_instance()) as client:
        resp = client.post("/items/echo?name=%20%20hello%20%20")
        assert resp.status_code == 200
        assert resp.json() == {"name": "HELLO"}


def test_public_and_roles_decorators_with_guard() -> None:
    class RoleGuard(CanActivate):
        async def can_activate(self, context: ExecutionContext) -> bool:
            if is_public(context.get_handler()):
                return True
            required = get_roles(context.get_handler())
            if not required:
                return True
            role = context.get_request().headers.get("X-Role", "")
            if role not in required:
                raise ForbiddenException("Insufficient role")
            return True

    @Controller("/admin")
    @UseGuards(RoleGuard)
    class AdminController:
        @Get("/public")
        @Public()
        async def public_route(self) -> dict[str, bool]:
            return {"ok": True}

        @Get("/secret")
        @Roles("admin")
        async def secret_route(self) -> dict[str, bool]:
            return {"secret": True}

    @App(name="admin", controllers=[AdminController])
    class AdminApp:
        pass

    nest_app = NestAPI().register_apps([AdminApp])
    with TestClient(nest_app.get_fastapi_instance()) as client:
        assert client.get("/admin/public").status_code == 200
        assert client.get("/admin/secret").status_code == 403
        assert client.get("/admin/secret", headers={"X-Role": "admin"}).status_code == 200


# ---------------------------------------------------------------------------
# End-to-end CLI workflow inside a scaffolded project
# ---------------------------------------------------------------------------


def test_cli_app_service_and_crud_resource_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Scaffold project
    res = runner.invoke(
        cli_app,
        ["new", "shop-api", "--dir", str(tmp_path), "--db", "sqlite", "--skip-install"],
    )
    assert res.exit_code == 0
    project_root = tmp_path / "shop-api"
    monkeypatch.chdir(project_root)

    # 2. Generate an app
    res_app = runner.invoke(cli_app, ["g", "app", "orders"])
    assert res_app.exit_code == 0, res_app.output
    assert (project_root / "src" / "apps" / "orders" / "app.py").exists()

    # 3. Generate a nested service
    res_svc = runner.invoke(cli_app, ["g", "service", "users/auth"])
    assert res_svc.exit_code == 0, res_svc.output
    assert (project_root / "src" / "apps" / "users" / "auth_service.py").exists()

    # 4. Generate a CRUD resource
    res_crud = runner.invoke(cli_app, ["g", "resource", "products", "--crud"])
    assert res_crud.exit_code == 0, res_crud.output
    products_dir = project_root / "src" / "apps" / "products"
    assert (products_dir / "app.py").exists()
    assert (products_dir / "controller.py").exists()
    assert (products_dir / "service.py").exists()
    assert (products_dir / "dto" / "create_product.py").exists()
    assert (products_dir / "dto" / "update_product.py").exists()
    assert (products_dir / "entities" / "product.py").exists()
    assert (products_dir / "tests" / "test_products.py").exists()

    # Verify auto-registration in src/app.py
    app_py = (project_root / "src" / "app.py").read_text()
    assert "OrdersApp" in app_py
    assert "ProductsApp" in app_py

    # 5. Boot generated project and test CRUD endpoints + validation + pagination
    monkeypatch.syspath_prepend(str(project_root / "src"))
    for mod_name in list(sys.modules):
        if mod_name in ("main", "app") or mod_name.startswith(
            ("apps", "common", "config", "database")
        ):
            del sys.modules[mod_name]

    import main  # type: ignore[import-not-found]

    with TestClient(main.fastapi_app) as client:
        # OrdersApp health route
        assert client.get("/orders/").status_code == 200

        # Products validation error (empty name)
        bad_resp = client.post("/products/", json={"name": ""})
        assert bad_resp.status_code == 422

        # Create two products
        r1 = client.post("/products/", json={"name": "Laptop", "description": "Pro"})
        assert r1.status_code == 201
        p1 = r1.json()
        r2 = client.post("/products/", json={"name": "Mouse"})
        assert r2.status_code == 201

        # Pagination
        page = client.get("/products/?skip=1&limit=1")
        assert page.status_code == 200
        assert len(page.json()) == 1

        # Get by ID
        assert client.get(f"/products/{p1['id']}").json()["name"] == "Laptop"

        # Update
        upd = client.patch(f"/products/{p1['id']}", json={"name": "Laptop M4"})
        assert upd.status_code == 200
        assert upd.json()["name"] == "Laptop M4"

        # Delete & 404
        assert client.delete(f"/products/{p1['id']}").status_code == 200
        assert client.get(f"/products/{p1['id']}").status_code == 404
