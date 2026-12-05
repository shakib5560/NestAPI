from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import NestAPIException
from nestapi_framework.common.interfaces import FactoryProvider
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module


def _load_env_file(path: str) -> None:
    """Parse a .env file and populate ``os.environ`` via ``os.environ.setdefault``."""
    try:
        with open(path) as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip("\"'")
                if key:
                    os.environ.setdefault(key, value)
    except OSError:
        pass


@Injectable(scope=Scope.SINGLETON)
class ConfigService:
    """Reads configuration from a .env file and from environment variables."""

    def __init__(self, env_file: str = ".env") -> None:
        _load_env_file(env_file)

    def get(self, key: str, default: str | None = None) -> str | None:
        """Return the string value for *key*, or *default* if absent."""
        return os.environ.get(key, default)

    def get_int(self, key: str, default: int | None = None) -> int | None:
        """Return the integer value for *key*, or *default* if absent or unparsable."""
        raw = os.environ.get(key)
        if raw is None:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    def get_bool(self, key: str, default: bool | None = None) -> bool | None:
        """Return the boolean value for *key*, or *default* if absent.

        Truthy string values: ``"1"``, ``"true"``, ``"yes"``, ``"on"`` (case-insensitive).
        Any other present value is treated as ``False``.
        """
        raw = os.environ.get(key)
        if raw is None:
            return default
        return raw.lower() in {"1", "true", "yes", "on"}

    def get_required(self, key: str) -> str:
        """Return the value for *key*, raising ``NestAPIException`` if it is not set."""
        value = os.environ.get(key)
        if value is None:
            raise NestAPIException(
                f"Required configuration key '{key}' is not set. "
                "Ensure it is defined in your .env file or environment variables."
            )
        return value

    @property
    def is_production(self) -> bool:
        """Return ``True`` when ``APP_ENV`` equals ``"production"``."""
        return os.environ.get("APP_ENV", "").lower() == "production"

    @property
    def is_development(self) -> bool:
        """Return ``True`` when ``APP_ENV`` equals ``"development"`` or is unset."""
        return os.environ.get("APP_ENV", "development").lower() == "development"


@dataclass(frozen=True)
class JwtConfig:
    """Configuration values for JWT token issuance and validation."""

    secret: str
    access_token_expire_minutes: int = field(default=30)
    refresh_token_expire_days: int = field(default=7)


class ConfigModule:
    """Factory for a dynamic NestAPI module that provides ``ConfigService``."""

    @classmethod
    def for_root(cls, env_file: str = ".env", is_global: bool = True) -> type[Any]:
        """Return a dynamic ``@Module`` that provides and exports ``ConfigService``.

        Args:
            env_file: Path to the ``.env`` file loaded by ``ConfigService``.
            is_global: When ``True`` (the default), marks the module with ``@Global()``,
                making ``ConfigService`` available application-wide without explicit imports.
        """
        _env_file = env_file

        def _factory() -> ConfigService:
            return ConfigService(_env_file)

        @Module(
            providers=[
                FactoryProvider(
                    provide=ConfigService,
                    use_factory=_factory,
                    inject=(),
                ),
            ],
            exports=[ConfigService],
        )
        class _ConfigDynamicModule:
            pass

        _ConfigDynamicModule.__name__ = "ConfigDynamicModule"

        if is_global:
            Global()(_ConfigDynamicModule)

        return _ConfigDynamicModule
