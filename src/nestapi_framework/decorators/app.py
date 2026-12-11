from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from nestapi_framework.common.interfaces import Provider
from nestapi_framework.decorators._localns import capture_localns
from nestapi_framework.decorators.module import MODULE_METADATA_KEY, ModuleMetadata

T = TypeVar("T", bound=type[Any])

APP_METADATA_KEY = "__nestapi_app__"


@dataclass(frozen=True, slots=True)
class AppMetadata:
    """Metadata attached to a Django-inspired domain app decorated with `@App`."""

    name: str
    prefix: str = ""
    description: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)
    version: str | None = None


def App(
    *,
    name: str | None = None,
    prefix: str = "",
    description: str = "",
    tags: Sequence[str] = (),
    version: str | None = None,
    imports: Sequence[Any] = (),
    controllers: Sequence[type[Any]] = (),
    providers: Sequence[Provider] = (),
    exports: Sequence[Any] = (),
    gateways: Sequence[type[Any]] = (),
) -> Callable[[T], T]:
    """Declare a domain application unit (Django-inspired app + NestJS module).

    An `@App`-decorated class is fully compatible with `@Module` and `ModuleLoader`,
    while also carrying domain-level metadata (`name`, `prefix`, `description`, `tags`, `version`)
    for `NestAPI.register_apps(...)`.
    """

    def decorator(cls: T) -> T:
        app_name = name or cls.__name__.removesuffix("App").lower() or cls.__name__.lower()
        normalized_prefix = ""
        if prefix:
            stripped = prefix.strip("/")
            normalized_prefix = f"/{stripped}" if stripped else ""
        app_meta = AppMetadata(
            name=app_name,
            prefix=normalized_prefix,
            description=description,
            tags=tuple(tags),
            version=version,
        )
        module_meta = ModuleMetadata(
            imports=tuple(imports),
            controllers=tuple(controllers),
            providers=tuple(providers),
            exports=tuple(exports),
            gateways=tuple(gateways),
        )
        setattr(cls, APP_METADATA_KEY, app_meta)
        setattr(cls, MODULE_METADATA_KEY, module_meta)
        capture_localns(cls)
        return cls

    return decorator


def get_app_metadata(cls: Any) -> AppMetadata | None:
    """Retrieve `@App` metadata from a class, or None if not decorated."""
    meta: AppMetadata | None = getattr(cls, APP_METADATA_KEY, None)
    return meta


def is_app(cls: Any) -> bool:
    """Return True if `cls` is decorated with `@App`."""
    return hasattr(cls, APP_METADATA_KEY)
