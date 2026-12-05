"""Tests for `nestapi new` project scaffolding.

Covers:
- Exit code is 0 for a sqlite project scaffold
- Expected files are created under the scaffolded project root
- app/main.py contains AppFactory.create
- prisma/schema.prisma contains "sqlite"
- .env contains DATABASE_URL
- Generated project is importable and fastapi_app responds to GET /openapi.json
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from nestapi_framework.cli.main import app

runner = CliRunner()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def scaffolded_project(tmp_path: Path) -> Path:
    """Scaffold `test-project` with sqlite in tmp_path and return the project root."""
    result = runner.invoke(
        app,
        ["new", "test-project", "--dir", str(tmp_path), "--db", "sqlite", "--skip-install"],
    )
    assert result.exit_code == 0, f"nestapi new failed:\n{result.output}"
    return tmp_path / "test-project"


# ---------------------------------------------------------------------------
# Exit code and file existence
# ---------------------------------------------------------------------------


def test_new_project_exit_code_zero(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["new", "my-app", "--dir", str(tmp_path), "--db", "sqlite", "--skip-install"],
    )
    assert result.exit_code == 0


def test_new_project_creates_app_init(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "app" / "__init__.py").exists()


def test_new_project_creates_app_main(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "app" / "main.py").exists()


def test_new_project_creates_app_module(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "app" / "app_module.py").exists()


def test_new_project_creates_users_module(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "app" / "modules" / "users" / "users_module.py").exists()


def test_new_project_creates_test_health(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "tests" / "test_health.py").exists()


def test_new_project_creates_prisma_schema(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "prisma" / "schema.prisma").exists()


def test_new_project_creates_env_file(scaffolded_project: Path) -> None:
    assert (scaffolded_project / ".env").exists()


def test_new_project_creates_pyproject_toml(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "pyproject.toml").exists()


def test_new_project_creates_readme(scaffolded_project: Path) -> None:
    assert (scaffolded_project / "README.md").exists()


# ---------------------------------------------------------------------------
# Content checks
# ---------------------------------------------------------------------------


def test_app_main_contains_app_factory_create(scaffolded_project: Path) -> None:
    content = (scaffolded_project / "app" / "main.py").read_text()
    assert "AppFactory.create" in content


def test_prisma_schema_contains_sqlite(scaffolded_project: Path) -> None:
    content = (scaffolded_project / "prisma" / "schema.prisma").read_text()
    assert "sqlite" in content


def test_env_file_contains_database_url(scaffolded_project: Path) -> None:
    content = (scaffolded_project / ".env").read_text()
    assert "DATABASE_URL" in content


# ---------------------------------------------------------------------------
# Import and HTTP test
# ---------------------------------------------------------------------------


def test_generated_project_imports_and_responds(
    scaffolded_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Add the scaffolded root to sys.path, import app.main, and verify GET /openapi.json."""
    project_root = str(scaffolded_project)

    # Isolate: remove any previously imported app.* modules from this or other tests
    for key in list(sys.modules.keys()):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]

    monkeypatch.syspath_prepend(project_root)

    try:
        import app.main as main_module  # type: ignore[import]

        fastapi_app = main_module.fastapi_app
        client = TestClient(fastapi_app)
        resp = client.get("/openapi.json")
        assert resp.status_code == 200
        data = resp.json()
        assert "openapi" in data
    finally:
        # Clean up sys.path and modules so other tests are not affected
        for key in list(sys.modules.keys()):
            if key == "app" or key.startswith("app."):
                del sys.modules[key]
        if project_root in sys.path:
            sys.path.remove(project_root)
