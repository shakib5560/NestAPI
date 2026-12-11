from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar, overload

from nestapi_framework.decorators._localns import capture_localns

T = TypeVar("T", bound=type[Any])

CONTROLLER_METADATA_KEY = "__nestapi_controller__"


@dataclass(frozen=True, slots=True)
class ControllerMetadata:
    """Metadata attached to a class decorated with `@Controller`."""

    prefix: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)
    version: str | None = None


def _normalize_prefix(prefix: str) -> str:
    if not prefix:
        return ""
    normalized = "/" + prefix.strip("/")
    return "" if normalized == "/" else normalized


@overload
def Controller(cls: T, /) -> T: ...


@overload
def Controller(
    prefix: str = "",
    /,
    *,
    tags: Sequence[str] | None = None,
    version: str | None = None,
) -> Callable[[T], T]: ...


@overload
def Controller(
    *,
    prefix: str = "",
    tags: Sequence[str] | None = None,
    version: str | None = None,
) -> Callable[[T], T]: ...


def Controller(
    cls_or_prefix: T | str = "",
    *,
    prefix: str | None = None,
    tags: Sequence[str] | None = None,
    version: str | None = None,
) -> T | Callable[[T], T]:
    """Mark a class as an HTTP controller with optional route prefix, version, and OpenAPI tags."""

    def apply(
        target: T,
        raw_prefix: str,
        raw_tags: Sequence[str] | None,
        raw_version: str | None,
    ) -> T:
        normalized_prefix = _normalize_prefix(raw_prefix)
        resolved_tags = tuple(raw_tags) if raw_tags is not None else ()
        normalized_version = raw_version.strip("/").lstrip("vV") if raw_version else None
        setattr(
            target,
            CONTROLLER_METADATA_KEY,
            ControllerMetadata(
                prefix=normalized_prefix,
                tags=resolved_tags,
                version=normalized_version,
            ),
        )
        capture_localns(target)
        return target

    if isinstance(cls_or_prefix, type):
        return apply(cls_or_prefix, "", tags, version)

    resolved_prefix = prefix if prefix is not None else cls_or_prefix

    def wrapper(target: T) -> T:
        return apply(target, resolved_prefix, tags, version)

    return wrapper


def get_controller_metadata(cls: type[Any]) -> ControllerMetadata | None:
    """Retrieve `@Controller` metadata from a class, or None if not decorated."""
    meta: ControllerMetadata | None = getattr(cls, CONTROLLER_METADATA_KEY, None)
    return meta
