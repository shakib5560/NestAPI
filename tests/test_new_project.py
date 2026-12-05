"""Tests for `nestapi new` project scaffolding (`src/` hybrid layout)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from nestapi_framework.cli.main import app

runner = CliRunner()


@pytest.fixture()
def scaffolded_project(tmp_path: Path) -> Path:
    """Scaffold `test-project` with sqlite in tmp_path and return the project root."""
    result = runner.invoke(
        app,
        ["new", "test-project", "--dir", str(tmp_path), "--db", "sqlite", "--skip-install"],
    )
    assert result.exit_code == 0, f"nestapi new failed:\n{result.output}"
    return tmp_path / "test-project"


def test_new_project_exit_code_zero(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["new", "my-app", "--dir", str(tmp_path), "--db", "sqlite", "--skip-install"],
    )
    assert result.exit_code == 0


def test_new_project_creates_src_layout(scaffolded_project: Path) -> None:
    expected = [
        "src/main.py",
        "src/app.py",
        "src/apps/users/__init__.py",
        "src/apps/users/app.py",
        "src/apps/users/controller.py",
        "src/apps/users/service.py",
        "src/apps/users/dto/create_user.py",
        "src/apps/users/dto/update_user.py",
        "src/apps/users/entities/user.py",
        "src/apps/users/tests/test_users.py",
        "src/common/guards/auth_guard.py",
        "src/common/guards/roles_guard.py",
        "src/common/middleware/request_logger.py",
        "src/common/interceptors/timing_interceptor.py",
        "src/common/pipes/strip_whitespace_pipe.py",
        "src/common/filters/http_exception_filter.py",
        "src/common/decorators/__init__.py",
        "src/common/exceptions/__init__.py",
        "src/config/settings.py",
        "src/config/environment.py",
        "src/database/database.py",
        "src/database/prisma_service.py",
        "src/database/prisma_client.py",
        "prisma/schema.prisma",
        "tests/test_app.py",
        ".env",
        ".env.example",
        ".gitignore",
        "pyproject.toml",
        "README.md",
    ]
    for rel in expected:
        assert (scaffolded_project / rel).exists(), f"Missing {rel}"


def test_src_main_and_app_contents(scaffolded_project: Path) -> None:
    main_content = (scaffolded_project / "src" / "main.py").read_text()
    app_content = (scaffolded_project / "src" / "app.py").read_text()
    assert "fastapi_app" in main_content
    assert "NestAPI(" in app_content
    assert "register_apps" in app_content
    assert "UsersApp" in app_content


def test_prisma_schema_contains_sqlite(scaffolded_project: Path) -> None:
    content = (scaffolded_project / "prisma" / "schema.prisma").read_text()
    assert "sqlite" in content


def test_env_file_contains_database_url(scaffolded_project: Path) -> None:
    content = (scaffolded_project / ".env").read_text()
    assert "DATABASE_URL" in content


def test_generated_project_imports_and_crud_work(
    scaffolded_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Import the scaffolded project and verify OpenAPI + Users CRUD endpoints."""
    src_dir = str(scaffolded_project / "src")
    monkeypatch.syspath_prepend(src_dir)

    # Clear cached top-level modules from any previous test runs
    for mod_name in list(sys.modules):
        if mod_name in ("main", "app") or mod_name.startswith(
            ("apps", "common", "config", "database")
        ):
            del sys.modules[mod_name]

    import main  # type: ignore[import-not-found]

    with TestClient(main.fastapi_app) as client:
        openapi_resp = client.get("/openapi.json")
        assert openapi_resp.status_code == 200
        assert "openapi" in openapi_resp.json()

        create_resp = client.post(
            "/users/",
            json={"name": "Alice", "email": "alice@example.com"},
        )
        assert create_resp.status_code == 201
        user_id = create_resp.json()["id"]

        list_resp = client.get("/users/")
        assert list_resp.status_code == 200
        assert any(u["id"] == user_id for u in list_resp.json())

        get_resp = client.get(f"/users/{user_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["email"] == "alice@example.com"

        patch_resp = client.patch(f"/users/{user_id}", json={"name": "Alice Updated"})
        assert patch_resp.status_code == 200
        assert patch_resp.json()["name"] == "Alice Updated"

        del_resp = client.delete(f"/users/{user_id}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        missing_resp = client.get(f"/users/{user_id}")
        assert missing_resp.status_code == 404
