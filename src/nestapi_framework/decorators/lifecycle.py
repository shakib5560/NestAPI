from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol, TypeVar, runtime_checkable

from nestapi_framework.common.interfaces import (
    CanActivate,
    ExceptionFilter,
    ExecutionContext,
    Interceptor,
    PipeTransform,
)

T = TypeVar("T")

GUARDS_METADATA_KEY = "__nestapi_guards__"
INTERCEPTORS_METADATA_KEY = "__nestapi_interceptors__"
FILTERS_METADATA_KEY = "__nestapi_filters__"
PIPES_METADATA_KEY = "__nestapi_pipes__"
CATCH_METADATA_KEY = "__nestapi_catch__"
CUSTOM_METADATA_KEY = "__nestapi_custom_metadata__"
PUBLIC_METADATA_KEY = "is_public"
ROLES_METADATA_KEY = "roles"
PERMISSIONS_METADATA_KEY = "permissions"
POLICIES_METADATA_KEY = "policies"


@runtime_checkable
class PolicyHandlerProtocol(Protocol):
    """Object-oriented ABAC policy handler evaluated by `PoliciesGuard`."""

    def handle(self, user: Any, context: ExecutionContext) -> bool | Awaitable[bool]: ...


PolicyHandler = Callable[[Any, ExecutionContext], bool | Awaitable[bool]] | PolicyHandlerProtocol


def UseGuards(*guards: type[CanActivate] | CanActivate) -> Callable[[T], T]:
    """Attach one or more Guards to a controller/gateway class or handler method."""

    def decorator(target: T) -> T:
        existing: tuple[type[CanActivate] | CanActivate, ...] = getattr(
            target, GUARDS_METADATA_KEY, ()
        )
        setattr(target, GUARDS_METADATA_KEY, (*existing, *guards))
        return target

    return decorator


def UseInterceptors(*interceptors: type[Interceptor] | Interceptor) -> Callable[[T], T]:
    """Attach one or more Interceptors to a controller/gateway class or handler method."""

    def decorator(target: T) -> T:
        existing: tuple[type[Interceptor] | Interceptor, ...] = getattr(
            target, INTERCEPTORS_METADATA_KEY, ()
        )
        setattr(target, INTERCEPTORS_METADATA_KEY, (*existing, *interceptors))
        return target

    return decorator


def UseFilters(*filters: type[ExceptionFilter] | ExceptionFilter) -> Callable[[T], T]:
    """Attach one or more ExceptionFilters to a controller/gateway class or handler method."""

    def decorator(target: T) -> T:
        existing: tuple[type[ExceptionFilter] | ExceptionFilter, ...] = getattr(
            target, FILTERS_METADATA_KEY, ()
        )
        setattr(target, FILTERS_METADATA_KEY, (*existing, *filters))
        return target

    return decorator


def Catch(*exceptions: type[Exception]) -> Callable[[type[Any]], type[Any]]:
    """Mark an `ExceptionFilter` class with the exception types it catches.

    If called with no arguments (`@Catch()`), catches all `Exception` subclasses.
    """

    def decorator(cls: type[Any]) -> type[Any]:
        caught = exceptions if exceptions else (Exception,)
        setattr(cls, CATCH_METADATA_KEY, caught)
        return cls

    return decorator


def get_guards_metadata(target: Any) -> tuple[type[CanActivate] | CanActivate, ...]:
    """Return guards attached to a controller class or method."""
    guards: tuple[type[CanActivate] | CanActivate, ...] = getattr(target, GUARDS_METADATA_KEY, ())
    return guards


def get_interceptors_metadata(target: Any) -> tuple[type[Interceptor] | Interceptor, ...]:
    """Return interceptors attached to a controller class or method."""
    interceptors: tuple[type[Interceptor] | Interceptor, ...] = getattr(
        target, INTERCEPTORS_METADATA_KEY, ()
    )
    return interceptors


def get_filters_metadata(target: Any) -> tuple[type[ExceptionFilter] | ExceptionFilter, ...]:
    """Return exception filters attached to a controller class or method."""
    filters: tuple[type[ExceptionFilter] | ExceptionFilter, ...] = getattr(
        target, FILTERS_METADATA_KEY, ()
    )
    return filters


def get_catch_metadata(filter_cls: type[Any]) -> tuple[type[Exception], ...]:
    """Return the exception types handled by an `ExceptionFilter` class."""
    caught: tuple[type[Exception], ...] = getattr(filter_cls, CATCH_METADATA_KEY, (Exception,))
    return caught


def UsePipes(*pipes: type[PipeTransform] | PipeTransform) -> Callable[[T], T]:
    """Attach one or more Pipes to a controller/gateway class or handler method."""

    def decorator(target: T) -> T:
        existing: tuple[type[PipeTransform] | PipeTransform, ...] = getattr(
            target, PIPES_METADATA_KEY, ()
        )
        setattr(target, PIPES_METADATA_KEY, (*existing, *pipes))
        return target

    return decorator


def get_pipes_metadata(target: Any) -> tuple[type[PipeTransform] | PipeTransform, ...]:
    """Return pipes attached to a controller class or method."""
    pipes: tuple[type[PipeTransform] | PipeTransform, ...] = getattr(target, PIPES_METADATA_KEY, ())
    return pipes


def SetMetadata(key: str, value: Any) -> Callable[[T], T]:
    """Attach custom metadata key/value to a controller class or route handler method."""

    def decorator(target: T) -> T:
        existing: dict[str, Any] = dict(getattr(target, CUSTOM_METADATA_KEY, {}))
        existing[key] = value
        setattr(target, CUSTOM_METADATA_KEY, existing)
        return target

    return decorator


def get_custom_metadata(key: str, target: Any, default: Any = None) -> Any:
    """Retrieve custom metadata attached via `@SetMetadata` from a class or method."""
    meta: dict[str, Any] = getattr(target, CUSTOM_METADATA_KEY, {})
    return meta.get(key, default)


def Public() -> Callable[[T], T]:
    """Mark a controller or route handler as publicly accessible (bypassing auth guards)."""
    return SetMetadata(PUBLIC_METADATA_KEY, True)


def is_public(target: Any) -> bool:
    """Return True if `@Public()` was applied to `target`."""
    return bool(get_custom_metadata(PUBLIC_METADATA_KEY, target, False))


def Roles(*roles: str) -> Callable[[T], T]:
    """Attach required roles metadata to a controller or route handler for RBAC guards."""
    return SetMetadata(ROLES_METADATA_KEY, roles)


def get_roles(target: Any) -> tuple[str, ...]:
    """Return the roles attached to `target` via `@Roles(...)`."""
    roles: tuple[str, ...] = get_custom_metadata(ROLES_METADATA_KEY, target, ())
    return roles


def Permissions(*permissions: str) -> Callable[[T], T]:
    """Attach fine-grained permission strings to a controller or route handler."""
    return SetMetadata(PERMISSIONS_METADATA_KEY, permissions)


def get_permissions(target: Any) -> tuple[str, ...]:
    """Return permission strings attached via `@Permissions(...)`."""
    perms: tuple[str, ...] = get_custom_metadata(PERMISSIONS_METADATA_KEY, target, ())
    return perms


def CheckPolicies(*policies: PolicyHandler | type[PolicyHandlerProtocol]) -> Callable[[T], T]:
    """Attach ABAC policy callbacks or policy classes to a controller or route handler."""
    return SetMetadata(POLICIES_METADATA_KEY, policies)


def get_policies(target: Any) -> tuple[PolicyHandler | type[PolicyHandlerProtocol], ...]:
    """Return policy handlers attached via `@CheckPolicies(...)`."""
    policies: tuple[PolicyHandler | type[PolicyHandlerProtocol], ...] = get_custom_metadata(
        POLICIES_METADATA_KEY, target, ()
    )
    return policies
