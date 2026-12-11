from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from nestapi_framework.common.interfaces import DynamicModule, Provider
from nestapi_framework.decorators._localns import capture_localns

T = TypeVar("T", bound=type[Any])

MODULE_METADATA_KEY = "__nestapi_module__"
GLOBAL_MODULE_METADATA_KEY = "__nestapi_global_module__"


@dataclass(frozen=True, slots=True)
class ModuleMetadata:
    """Metadata attached to a class decorated with `@Module`."""

    imports: tuple[Any, ...] = field(default_factory=tuple)
    controllers: tuple[type[Any], ...] = field(default_factory=tuple)
    providers: tuple[Provider, ...] = field(default_factory=tuple)
    exports: tuple[Any, ...] = field(default_factory=tuple)
    gateways: tuple[type[Any], ...] = field(default_factory=tuple)


def Module(
    *,
    imports: Sequence[Any] = (),
    controllers: Sequence[type[Any]] = (),
    providers: Sequence[Provider] = (),
    exports: Sequence[Any] = (),
    gateways: Sequence[type[Any]] = (),
) -> Callable[[T], T]:
    """Declare a NestAPI module with its imports, controllers, providers, gateways, and exports."""

    def decorator(cls: T) -> T:
        metadata = ModuleMetadata(
            imports=tuple(imports),
            controllers=tuple(controllers),
            providers=tuple(providers),
            exports=tuple(exports),
            gateways=tuple(gateways),
        )
        setattr(cls, MODULE_METADATA_KEY, metadata)
        capture_localns(cls)
        return cls

    return decorator


def Global() -> Callable[[T], T]:
    """Mark a `@Module` class as global so its exports are visible application-wide."""

    def decorator(cls: T) -> T:
        setattr(cls, GLOBAL_MODULE_METADATA_KEY, True)
        return cls

    return decorator


def is_global_module(cls_or_dynamic: Any) -> bool:
    """Return ``True`` if ``cls_or_dynamic`` carries the ``@Global()`` marker."""
    if isinstance(cls_or_dynamic, DynamicModule):
        return cls_or_dynamic.is_global or bool(
            getattr(cls_or_dynamic.module, GLOBAL_MODULE_METADATA_KEY, False)
        )
    return bool(getattr(cls_or_dynamic, GLOBAL_MODULE_METADATA_KEY, False))


def get_module_metadata(cls_or_dynamic: Any) -> ModuleMetadata | None:
    """Retrieve `@Module` metadata from a class or `DynamicModule`, or None if not decorated."""
    if isinstance(cls_or_dynamic, DynamicModule):
        base_meta: ModuleMetadata | None = getattr(cls_or_dynamic.module, MODULE_METADATA_KEY, None)
        base_imports = base_meta.imports if base_meta else ()
        base_controllers = base_meta.controllers if base_meta else ()
        base_providers = base_meta.providers if base_meta else ()
        base_exports = base_meta.exports if base_meta else ()
        base_gateways = base_meta.gateways if base_meta else ()
        return ModuleMetadata(
            imports=(*base_imports, *cls_or_dynamic.imports),
            controllers=(*base_controllers, *cls_or_dynamic.controllers),
            providers=(*base_providers, *cls_or_dynamic.providers),
            exports=(*base_exports, *cls_or_dynamic.exports),
            gateways=(*base_gateways, *cls_or_dynamic.gateways),
        )
    meta: ModuleMetadata | None = getattr(cls_or_dynamic, MODULE_METADATA_KEY, None)
    return meta
