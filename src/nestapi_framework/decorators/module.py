from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from nestapi_framework.common.interfaces import Provider

T = TypeVar("T", bound=type[Any])

MODULE_METADATA_KEY = "__nestapi_module__"
GLOBAL_MODULE_METADATA_KEY = "__nestapi_global_module__"


@dataclass(frozen=True, slots=True)
class ModuleMetadata:
    """Metadata attached to a class decorated with `@Module`."""

    imports: tuple[type[Any], ...] = field(default_factory=tuple)
    controllers: tuple[type[Any], ...] = field(default_factory=tuple)
    providers: tuple[Provider, ...] = field(default_factory=tuple)
    exports: tuple[Any, ...] = field(default_factory=tuple)


def Module(
    *,
    imports: Sequence[type[Any]] = (),
    controllers: Sequence[type[Any]] = (),
    providers: Sequence[Provider] = (),
    exports: Sequence[Any] = (),
) -> Callable[[T], T]:
    """Declare a NestAPI module with its imports, controllers, providers, and exports."""

    def decorator(cls: T) -> T:
        metadata = ModuleMetadata(
            imports=tuple(imports),
            controllers=tuple(controllers),
            providers=tuple(providers),
            exports=tuple(exports),
        )
        setattr(cls, MODULE_METADATA_KEY, metadata)
        return cls

    return decorator


def Global() -> Callable[[T], T]:
    """Mark a `@Module` class as global so its exports are visible application-wide.

    Can be stacked in either order relative to `@Module`:

        @Global()
        @Module(providers=[...], exports=[...])
        class CoreModule: ...

        # or equivalently:

        @Module(providers=[...], exports=[...])
        @Global()
        class CoreModule: ...

    A class decorated with `@Global()` but *not* with `@Module()` is not treated as a valid
    module; `ModuleLoader` will raise `NestAPIException` as usual when it encounters it.

    Private providers (those absent from `exports`) are never leaked to other modules,
    regardless of the `@Global()` marker.
    """

    def decorator(cls: T) -> T:
        setattr(cls, GLOBAL_MODULE_METADATA_KEY, True)
        return cls

    return decorator


def is_global_module(cls: type[Any]) -> bool:
    """Return ``True`` if ``cls`` carries the ``@Global()`` marker."""
    return bool(getattr(cls, GLOBAL_MODULE_METADATA_KEY, False))


def get_module_metadata(cls: type[Any]) -> ModuleMetadata | None:
    """Retrieve `@Module` metadata from a class, or None if not decorated."""
    meta: ModuleMetadata | None = getattr(cls, MODULE_METADATA_KEY, None)
    return meta
