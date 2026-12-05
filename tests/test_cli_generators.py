"""Tests for CLI generator commands.

Covers:
- nestapi generate module creates __init__.py, service, controller, module files
- nestapi generate controller creates controller file
- nestapi generate service creates service file
- nestapi generate guard creates guard file with can_activate
- nestapi generate middleware creates middleware file
- nestapi generate interceptor creates interceptor file
- nestapi generate pipe creates pipe file
- Running a generator twice skips the existing file (exit code 0, no crash)
- nestapi --version prints "0.1.0"
"""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from nestapi_framework.cli.main import app

runner = CliRunner()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _invoke(*args: str) -> object:
    """Invoke the CLI app and return the result."""
    return runner.invoke(app, list(args))


# ---------------------------------------------------------------------------
# generate module
# ---------------------------------------------------------------------------


def test_generate_module_creates_all_files(tmp_path: Path) -> None:
    result = _invoke("generate", "module", "orders", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]

    module_dir = tmp_path / "orders"
    assert (module_dir / "__init__.py").exists()
    assert (module_dir / "orders_service.py").exists()
    assert (module_dir / "orders_controller.py").exists()
    assert (module_dir / "orders_module.py").exists()


def test_generate_module_module_file_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "module", "orders", "--path", str(tmp_path))
    content = (tmp_path / "orders" / "orders_module.py").read_text()
    assert "class OrdersModule" in content


def test_generate_module_service_file_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "module", "orders", "--path", str(tmp_path))
    content = (tmp_path / "orders" / "orders_service.py").read_text()
    assert "class OrdersService" in content


def test_generate_module_controller_file_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "module", "orders", "--path", str(tmp_path))
    content = (tmp_path / "orders" / "orders_controller.py").read_text()
    assert "class OrdersController" in content


# ---------------------------------------------------------------------------
# generate controller
# ---------------------------------------------------------------------------


def test_generate_controller_creates_file(tmp_path: Path) -> None:
    result = _invoke("generate", "controller", "products", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert (tmp_path / "products_controller.py").exists()


def test_generate_controller_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "controller", "products", "--path", str(tmp_path))
    content = (tmp_path / "products_controller.py").read_text()
    assert "class ProductsController" in content


# ---------------------------------------------------------------------------
# generate service
# ---------------------------------------------------------------------------


def test_generate_service_creates_file(tmp_path: Path) -> None:
    result = _invoke("generate", "service", "payments", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert (tmp_path / "payments_service.py").exists()


def test_generate_service_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "service", "payments", "--path", str(tmp_path))
    content = (tmp_path / "payments_service.py").read_text()
    assert "class PaymentsService" in content


# ---------------------------------------------------------------------------
# generate guard
# ---------------------------------------------------------------------------


def test_generate_guard_creates_file(tmp_path: Path) -> None:
    result = _invoke("generate", "guard", "auth", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert (tmp_path / "auth_guard.py").exists()


def test_generate_guard_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "guard", "auth", "--path", str(tmp_path))
    content = (tmp_path / "auth_guard.py").read_text()
    assert "class AuthGuard" in content


def test_generate_guard_has_can_activate(tmp_path: Path) -> None:
    _invoke("generate", "guard", "auth", "--path", str(tmp_path))
    content = (tmp_path / "auth_guard.py").read_text()
    assert "can_activate" in content


# ---------------------------------------------------------------------------
# generate middleware
# ---------------------------------------------------------------------------


def test_generate_middleware_creates_file(tmp_path: Path) -> None:
    result = _invoke("generate", "middleware", "logging", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert (tmp_path / "logging_middleware.py").exists()


def test_generate_middleware_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "middleware", "logging", "--path", str(tmp_path))
    content = (tmp_path / "logging_middleware.py").read_text()
    assert "class LoggingMiddleware" in content


# ---------------------------------------------------------------------------
# generate interceptor
# ---------------------------------------------------------------------------


def test_generate_interceptor_creates_file(tmp_path: Path) -> None:
    result = _invoke("generate", "interceptor", "timing", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert (tmp_path / "timing_interceptor.py").exists()


def test_generate_interceptor_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "interceptor", "timing", "--path", str(tmp_path))
    content = (tmp_path / "timing_interceptor.py").read_text()
    assert "class TimingInterceptor" in content


# ---------------------------------------------------------------------------
# generate pipe
# ---------------------------------------------------------------------------


def test_generate_pipe_creates_file(tmp_path: Path) -> None:
    result = _invoke("generate", "pipe", "validation", "--path", str(tmp_path))
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert (tmp_path / "validation_pipe.py").exists()


def test_generate_pipe_has_correct_class(tmp_path: Path) -> None:
    _invoke("generate", "pipe", "validation", "--path", str(tmp_path))
    content = (tmp_path / "validation_pipe.py").read_text()
    assert "class ValidationPipe" in content


# ---------------------------------------------------------------------------
# Idempotency: running generator twice skips existing file
# ---------------------------------------------------------------------------


def test_generate_twice_skips_existing_file(tmp_path: Path) -> None:
    """Running the same generator twice must not crash and must exit with code 0."""
    result1 = _invoke("generate", "service", "idempotent", "--path", str(tmp_path))
    assert result1.exit_code == 0  # type: ignore[union-attr]

    # Capture the original content
    svc_file = tmp_path / "idempotent_service.py"
    original_content = svc_file.read_text()

    result2 = _invoke("generate", "service", "idempotent", "--path", str(tmp_path))
    assert result2.exit_code == 0  # type: ignore[union-attr]

    # File must not have been overwritten
    assert svc_file.read_text() == original_content


def test_generate_module_twice_skips_all_existing_files(tmp_path: Path) -> None:
    """Running generate module twice must exit cleanly and preserve original files."""
    _invoke("generate", "module", "widgets", "--path", str(tmp_path))

    module_dir = tmp_path / "widgets"
    originals = {
        f: (module_dir / f).read_text()
        for f in [
            "__init__.py",
            "widgets_module.py",
            "widgets_service.py",
            "widgets_controller.py",
        ]
    }

    result2 = _invoke("generate", "module", "widgets", "--path", str(tmp_path))
    assert result2.exit_code == 0  # type: ignore[union-attr]

    for fname, original in originals.items():
        assert (module_dir / fname).read_text() == original


# ---------------------------------------------------------------------------
# --version flag
# ---------------------------------------------------------------------------


def test_version_flag_prints_version() -> None:
    from nestapi_framework import __version__

    result = _invoke("--version")
    assert result.exit_code == 0  # type: ignore[union-attr]
    assert __version__ in result.output  # type: ignore[union-attr]
