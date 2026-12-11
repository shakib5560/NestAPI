from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import ConfigValidationException, NestAPIException
from nestapi_framework.common.interfaces import FactoryProvider, Provider, ValueProvider
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module

TSchema = TypeVar("TSchema")

_INTERP_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def parse_env_content(content: str, base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Parse `.env` text supporting `export`, multiline quotes, inline comments, and `${VAR}`."""
    parsed: dict[str, str] = {}
    lookup_base = dict(base_env) if base_env is not None else {}
    lines = content.splitlines()
    idx = 0
    total = len(lines)

    while idx < total:
        raw_line = lines[idx].strip()
        idx += 1
        if not raw_line or raw_line.startswith("#"):
            continue
        if raw_line.startswith("export "):
            raw_line = raw_line[len("export ") :].strip()
        if "=" not in raw_line:
            continue

        key, _, rest = raw_line.partition("=")
        key = key.strip()
        if not key:
            continue

        val_str = rest.strip()
        if val_str.startswith(('"', "'")):
            quote_char = val_str[0]
            buf = val_str[1:]
            # Collect multiline quoted values if closing quote is not on the first line
            while True:
                close_pos = _find_unescaped_quote(buf, quote_char)
                if close_pos != -1:
                    inner = buf[:close_pos]
                    break
                if idx >= total:
                    inner = buf
                    break
                buf += "\n" + lines[idx]
                idx += 1
            if quote_char == '"':
                inner = (
                    inner.replace("\\n", "\n")
                    .replace("\\r", "\r")
                    .replace("\\t", "\t")
                    .replace('\\"', '"')
                )
            value = inner
        else:
            # Strip unquoted inline comments (` # ...`)
            comment_pos = val_str.find(" #")
            if comment_pos != -1:
                val_str = val_str[:comment_pos].rstrip()
            value = val_str

        def _replace_var(match: re.Match[str]) -> str:
            var_name = match.group(1)
            default_val = match.group(2) or ""
            if var_name in parsed:
                return parsed[var_name]
            if var_name in lookup_base:
                return lookup_base[var_name]
            return os.environ.get(var_name, default_val)

        parsed[key] = _INTERP_RE.sub(_replace_var, value)

    return parsed


def _find_unescaped_quote(text: str, quote_char: str) -> int:
    escaped = False
    for i, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == quote_char:
            return i
    return -1


def parse_env_file(path: str) -> dict[str, str]:
    """Read and parse a `.env` file into a dictionary without mutating `os.environ`."""
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_env_content(fh.read(), os.environ)
    except OSError:
        return {}


@Injectable(scope=Scope.SINGLETON)
class ConfigService:
    """Reads configuration from `.env` files, environment variables, and typed schemas."""

    def __init__(
        self,
        env_file: str = ".env",
        *,
        export_to_environ: bool = True,
        overrides: Mapping[str, str] | None = None,
    ) -> None:
        self._file_values = parse_env_file(env_file)
        if export_to_environ:
            for k, v in self._file_values.items():
                os.environ.setdefault(k, v)
        self._overrides: dict[str, str] = dict(overrides) if overrides else {}

    def _lookup(self, key: str) -> str | None:
        if key in self._overrides:
            return self._overrides[key]
        env_val = os.environ.get(key)
        if env_val is not None:
            return env_val
        return self._file_values.get(key)

    def get(self, key: str, default: str | None = None) -> str | None:
        """Return the string value for *key*, or *default* if absent."""
        val = self._lookup(key)
        return val if val is not None else default

    def get_int(self, key: str, default: int | None = None) -> int | None:
        """Return the integer value for *key*, or *default* if absent or unparsable."""
        raw = self._lookup(key)
        if raw is None:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    def get_float(self, key: str, default: float | None = None) -> float | None:
        """Return the float value for *key*, or *default* if absent or unparsable."""
        raw = self._lookup(key)
        if raw is None:
            return default
        try:
            return float(raw)
        except ValueError:
            return default

    def get_bool(self, key: str, default: bool | None = None) -> bool | None:
        """Return the boolean value for *key*, or *default* if absent."""
        raw = self._lookup(key)
        if raw is None:
            return default
        return raw.lower() in {"1", "true", "yes", "on"}

    def get_list(
        self,
        key: str,
        *,
        separator: str = ",",
        default: list[str] | None = None,
    ) -> list[str]:
        """Split a delimited configuration string into a stripped list of strings."""
        raw = self._lookup(key)
        if raw is None:
            return list(default) if default is not None else []
        return [item.strip() for item in raw.split(separator) if item.strip()]

    def get_required(self, key: str) -> str:
        """Return the value for *key*, raising ``NestAPIException`` if it is not set."""
        value = self._lookup(key)
        if value is None:
            raise NestAPIException(
                f"Required configuration key '{key}' is not set. "
                "Ensure it is defined in your .env file or environment variables."
            )
        return value

    def to_dict(self) -> dict[str, str]:
        """Return merged configuration key-values (`.env` < `os.environ` < `overrides`)."""
        merged = dict(self._file_values)
        merged.update(os.environ)
        merged.update(self._overrides)
        return merged

    def validate_schema(self, schema_cls: type[TSchema]) -> TSchema:
        """Validate environment variables against a Pydantic `BaseModel` or `@dataclass`."""
        merged = self.to_dict()
        upper_map = {k.upper(): v for k, v in merged.items()}

        if isinstance(schema_cls, type) and issubclass(schema_cls, BaseModel):
            payload: dict[str, Any] = {}
            for f_name, f_info in schema_cls.model_fields.items():
                candidates = [f_name, f_name.upper()]
                if f_info.alias:
                    candidates.extend([f_info.alias, f_info.alias.upper()])
                for cand in candidates:
                    if cand in merged:
                        payload[f_name] = merged[cand]
                        break
                    if cand.upper() in upper_map:
                        payload[f_name] = upper_map[cand.upper()]
                        break
            try:
                validated_model: Any = schema_cls.model_validate(payload)
                return validated_model  # type: ignore[no-any-return]
            except ValidationError as exc:
                errs = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
                raise ConfigValidationException(schema_cls.__name__, errs) from exc

        if is_dataclass(schema_cls):
            dc_kwargs: dict[str, Any] = {}
            missing: list[str] = []
            for f in fields(schema_cls):
                raw_val = merged.get(f.name, upper_map.get(f.name.upper()))
                if raw_val is not None:
                    dc_kwargs[f.name] = raw_val
                elif f.default is field and f.default_factory is field:  # pragma: no cover
                    missing.append(f"{f.name}: field required")
            try:
                dc_inst: Any = schema_cls(**dc_kwargs)
                return dc_inst  # type: ignore[no-any-return]
            except TypeError as exc:
                raise ConfigValidationException(schema_cls.__name__, [str(exc)]) from exc

        raise NestAPIException(
            f"Unsupported config schema '{schema_cls}'. Expected a Pydantic BaseModel or dataclass."
        )

    @property
    def is_production(self) -> bool:
        """Return ``True`` when ``APP_ENV`` equals ``"production"``."""
        return (self._lookup("APP_ENV") or "").lower() == "production"

    @property
    def is_development(self) -> bool:
        """Return ``True`` when ``APP_ENV`` equals ``"development"`` or is unset."""
        return (self._lookup("APP_ENV") or "development").lower() == "development"


@dataclass(frozen=True)
class JwtConfig:
    """Configuration values for JWT token issuance and validation."""

    secret: str
    access_token_expire_minutes: int = field(default=30)
    refresh_token_expire_days: int = field(default=7)


class ConfigModule:
    """Factory for a dynamic NestAPI module providing `ConfigService` and typed settings."""

    @classmethod
    def for_root(
        cls,
        env_file: str = ".env",
        is_global: bool = True,
        *,
        schema: type[Any] | None = None,
        export_to_environ: bool = True,
        overrides: Mapping[str, str] | None = None,
    ) -> type[Any]:
        """Return a dynamic `@Module` providing `ConfigService` (and validated `schema` if set)."""
        svc = ConfigService(
            env_file=env_file,
            export_to_environ=export_to_environ,
            overrides=overrides,
        )
        providers: list[Provider] = [ValueProvider(provide=ConfigService, use_value=svc)]
        exports: list[Any] = [ConfigService]

        if schema is not None:
            validated = svc.validate_schema(schema)
            providers.append(ValueProvider(provide=schema, use_value=validated))
            exports.append(schema)

        @Module(providers=providers, exports=exports)
        class _ConfigDynamicModule:
            pass

        _ConfigDynamicModule.__name__ = "ConfigDynamicModule"
        if is_global:
            Global()(_ConfigDynamicModule)
        return _ConfigDynamicModule

    @classmethod
    def for_root_async(
        cls,
        *,
        use_factory: Callable[..., ConfigService | dict[str, Any]],
        imports: Sequence[Any] = (),
        inject: Sequence[Any] = (),
        is_global: bool = True,
    ) -> type[Any]:
        """Asynchronously configure `ConfigModule` using DI dependencies."""

        async def _factory(*deps: Any) -> ConfigService:
            import inspect

            raw = use_factory(*deps)
            res = await raw if inspect.isawaitable(raw) else raw
            if isinstance(res, ConfigService):
                return res
            return ConfigService(**res)

        @Module(
            imports=imports,
            providers=[
                FactoryProvider(
                    provide=ConfigService,
                    use_factory=_factory,
                    inject=inject,
                )
            ],
            exports=[ConfigService],
        )
        class _ConfigAsyncDynamicModule:
            pass

        _ConfigAsyncDynamicModule.__name__ = "ConfigAsyncDynamicModule"
        if is_global:
            Global()(_ConfigAsyncDynamicModule)
        return _ConfigAsyncDynamicModule
