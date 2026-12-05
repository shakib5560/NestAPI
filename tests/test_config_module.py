"""Tests for ConfigService and ConfigModule.

Covers:
- ConfigService.get() returns env variable
- ConfigService.get() returns default when key absent
- ConfigService.get_int() parses ints and returns default on bad value
- ConfigService.get_bool() parses truthy strings and falsy
- ConfigService.get_required() raises NestAPIException when key absent
- ConfigService.is_production when APP_ENV=production
- ConfigService.is_development when APP_ENV=development or unset
- ConfigModule.for_root() is_global=True marks module as global
- ConfigModule.for_root() is_global=False does not mark global
- ConfigService resolves from AppFactory in an AppModule that imports ConfigModule
"""

from __future__ import annotations

import pytest

from nestapi_framework import AppFactory, Module, NestAPIException, is_global_module
from nestapi_framework.config import ConfigModule, ConfigService

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_NO_ENV_FILE = "/tmp/nonexistent_config_test_12345.env"


def _make_config() -> ConfigService:
    """Return a ConfigService that skips file I/O (file does not exist)."""
    return ConfigService(env_file=_NO_ENV_FILE)


# ---------------------------------------------------------------------------
# ConfigService.get()
# ---------------------------------------------------------------------------


def test_get_returns_env_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_VAR_GET", "hello")
    svc = _make_config()
    assert svc.get("TEST_VAR_GET") == "hello"


def test_get_returns_default_when_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_VAR_ABSENT", raising=False)
    svc = _make_config()
    assert svc.get("TEST_VAR_ABSENT", "fallback") == "fallback"


def test_get_returns_none_default_when_absent_and_no_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TEST_VAR_ABSENT2", raising=False)
    svc = _make_config()
    assert svc.get("TEST_VAR_ABSENT2") is None


# ---------------------------------------------------------------------------
# ConfigService.get_int()
# ---------------------------------------------------------------------------


def test_get_int_parses_valid_integer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_INT", "42")
    svc = _make_config()
    assert svc.get_int("TEST_INT") == 42


def test_get_int_returns_default_when_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_INT_ABSENT", raising=False)
    svc = _make_config()
    assert svc.get_int("TEST_INT_ABSENT", 99) == 99


def test_get_int_returns_default_on_bad_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_INT_BAD", "not-a-number")
    svc = _make_config()
    assert svc.get_int("TEST_INT_BAD", 7) == 7


def test_get_int_returns_none_default_on_bad_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_INT_BAD2", "nope")
    svc = _make_config()
    assert svc.get_int("TEST_INT_BAD2") is None


# ---------------------------------------------------------------------------
# ConfigService.get_bool()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("truthy", ["1", "true", "yes", "on", "TRUE", "YES", "ON"])
def test_get_bool_truthy_strings(monkeypatch: pytest.MonkeyPatch, truthy: str) -> None:
    monkeypatch.setenv("TEST_BOOL_T", truthy)
    svc = _make_config()
    assert svc.get_bool("TEST_BOOL_T") is True


@pytest.mark.parametrize("falsy", ["0", "false", "no", "off", "False", "NO"])
def test_get_bool_falsy_strings(monkeypatch: pytest.MonkeyPatch, falsy: str) -> None:
    monkeypatch.setenv("TEST_BOOL_F", falsy)
    svc = _make_config()
    assert svc.get_bool("TEST_BOOL_F") is False


def test_get_bool_returns_default_when_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_BOOL_ABSENT", raising=False)
    svc = _make_config()
    assert svc.get_bool("TEST_BOOL_ABSENT", default=True) is True


def test_get_bool_returns_none_when_absent_no_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_BOOL_ABSENT2", raising=False)
    svc = _make_config()
    assert svc.get_bool("TEST_BOOL_ABSENT2") is None


# ---------------------------------------------------------------------------
# ConfigService.get_required()
# ---------------------------------------------------------------------------


def test_get_required_returns_value_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_REQ", "present")
    svc = _make_config()
    assert svc.get_required("TEST_REQ") == "present"


def test_get_required_raises_when_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_REQ_MISSING", raising=False)
    svc = _make_config()
    with pytest.raises(NestAPIException, match="TEST_REQ_MISSING"):
        svc.get_required("TEST_REQ_MISSING")


# ---------------------------------------------------------------------------
# ConfigService.is_production / is_development
# ---------------------------------------------------------------------------


def test_is_production_true_when_app_env_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    svc = _make_config()
    assert svc.is_production is True
    assert svc.is_development is False


def test_is_production_false_when_app_env_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    svc = _make_config()
    assert svc.is_production is False
    assert svc.is_development is True


def test_is_development_true_when_app_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    svc = _make_config()
    assert svc.is_development is True
    assert svc.is_production is False


def test_is_production_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "PRODUCTION")
    svc = _make_config()
    assert svc.is_production is True


# ---------------------------------------------------------------------------
# ConfigModule.for_root() — global flag
# ---------------------------------------------------------------------------


def test_config_module_for_root_is_global_true() -> None:
    mod = ConfigModule.for_root(env_file=_NO_ENV_FILE, is_global=True)
    assert is_global_module(mod) is True


def test_config_module_for_root_is_global_false() -> None:
    mod = ConfigModule.for_root(env_file=_NO_ENV_FILE, is_global=False)
    assert is_global_module(mod) is False


def test_config_module_for_root_is_global_by_default() -> None:
    mod = ConfigModule.for_root(env_file=_NO_ENV_FILE)
    assert is_global_module(mod) is True


# ---------------------------------------------------------------------------
# ConfigService resolved via AppFactory
# ---------------------------------------------------------------------------


def test_config_service_resolves_from_app_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MYAPP_SECRET", "resolved-value")

    config_mod = ConfigModule.for_root(env_file=_NO_ENV_FILE, is_global=True)

    @Module(imports=[config_mod])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)
    svc = app.resolve(ConfigService)
    assert svc.get("MYAPP_SECRET") == "resolved-value"


def test_config_service_resolved_instance_is_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    config_mod = ConfigModule.for_root(env_file=_NO_ENV_FILE, is_global=True)

    @Module(imports=[config_mod])
    class AppModule:
        pass

    app = AppFactory.create(AppModule)
    svc1 = app.resolve(ConfigService)
    svc2 = app.resolve(ConfigService)
    assert svc1 is svc2
