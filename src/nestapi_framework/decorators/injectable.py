from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar, overload

from nestapi_framework.common.enums import Scope
from nestapi_framework.decorators._localns import capture_localns

T = TypeVar("T", bound=type[Any])

INJECTABLE_METADATA_KEY = "__nestapi_injectable__"


@dataclass(frozen=True, slots=True)
class InjectableMetadata:
    """Metadata attached to a class decorated with `@Injectable`."""

    scope: Scope = Scope.SINGLETON


@overload
def Injectable(cls: T, /) -> T: ...


@overload
def Injectable(*, scope: Scope = Scope.SINGLETON) -> Callable[[T], T]: ...


@overload
def Injectable(scope: Scope = Scope.SINGLETON) -> Callable[[T], T]: ...


def Injectable(
    cls_or_scope: T | Scope | None = None,
    /,
    *,
    scope: Scope = Scope.SINGLETON,
) -> T | Callable[[T], T]:
    """Mark a class as injectable by the IoC container with a given lifetime scope."""

    def decorator(target: T, resolved_scope: Scope) -> T:
        setattr(target, INJECTABLE_METADATA_KEY, InjectableMetadata(scope=resolved_scope))
        capture_localns(target)
        return target

    if isinstance(cls_or_scope, type):
        return decorator(cls_or_scope, scope)

    actual_scope = cls_or_scope if isinstance(cls_or_scope, Scope) else scope

    def wrapper(target: T) -> T:
        return decorator(target, actual_scope)

    return wrapper


def get_injectable_metadata(cls: type[Any]) -> InjectableMetadata | None:
    """Retrieve `@Injectable` metadata from a class, or None if not decorated."""
    meta: InjectableMetadata | None = getattr(cls, INJECTABLE_METADATA_KEY, None)
    return meta
