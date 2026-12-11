from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, TypeVar

from pydantic import BaseModel

from nestapi_framework.common.exceptions import BadRequestException, UnauthorizedException
from nestapi_framework.common.interfaces import ExecutionContext
from nestapi_framework.concurrency.context import RequestContext

TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class ParamResolver:
    """Metadata marker inside `typing.Annotated` resolved after Guards with `ExecutionContext`."""

    extractor: Callable[[ExecutionContext], Any]

    async def resolve(self, context: ExecutionContext) -> Any:
        raw = self.extractor(context)
        return await raw if inspect.isawaitable(raw) else raw


def extract_param_resolver(annotation: Any) -> ParamResolver | None:
    """Return the `ParamResolver` attached to an `Annotated[...]` parameter, if present."""
    metadata = getattr(annotation, "__metadata__", None)
    if metadata is not None:
        for item in metadata:
            if isinstance(item, ParamResolver):
                return item
    if isinstance(annotation, ParamResolver):
        return annotation
    return None


def _extract_optional_user(context: ExecutionContext) -> Any | None:
    ctx_user = RequestContext.get_user()
    if ctx_user is not None:
        return ctx_user
    if context.request is not None:
        state = getattr(context.request, "state", None)
        if state is not None:
            return getattr(state, "user", None)
    if context.websocket is not None:
        state = getattr(context.websocket, "state", None)
        if state is not None:
            return getattr(state, "user", None)
    return None


def _extract_required_user(context: ExecutionContext) -> Any:
    user = _extract_optional_user(context)
    if user is None:
        raise UnauthorizedException("Authentication required")
    return user


def _extract_optional_tenant(context: ExecutionContext) -> str | None:
    tid = RequestContext.get_tenant_id()
    if tid is not None:
        return tid
    if context.request is not None:
        val: str | None = context.get_request().headers.get("X-Tenant-ID")
        return val
    return None


def _extract_required_tenant(context: ExecutionContext) -> str:
    tid = _extract_optional_tenant(context)
    if not tid:
        raise BadRequestException("Missing X-Tenant-ID header")
    return tid


def _extract_request_id(context: ExecutionContext) -> str:
    rid = RequestContext.get_request_id()
    if rid is not None:
        return rid
    if context.request is not None:
        val: str = context.get_request().headers.get("X-Request-ID", "")
        return val
    return ""


def _extract_client_ip(context: ExecutionContext) -> str:
    req = context.get_request()
    forwarded: str | None = req.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip: str | None = req.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    if req.client is not None:
        return req.client.host
    return "127.0.0.1"


def _extract_user_agent(context: ExecutionContext) -> str:
    val: str = context.get_request().headers.get("User-Agent", "")
    return val


CurrentUser = Annotated[Any, ParamResolver(_extract_required_user)]
OptionalUser = Annotated[Any | None, ParamResolver(_extract_optional_user)]
CurrentTenant = Annotated[str, ParamResolver(_extract_required_tenant)]
OptionalTenant = Annotated[str | None, ParamResolver(_extract_optional_tenant)]
RequestId = Annotated[str, ParamResolver(_extract_request_id)]
ClientIp = Annotated[str, ParamResolver(_extract_client_ip)]
UserAgent = Annotated[str, ParamResolver(_extract_user_agent)]


def CurrentUserAs(schema_cls: type[TModel]) -> ParamResolver:
    """Return a `ParamResolver` marker for `Annotated[UserDTO, CurrentUserAs(UserDTO)]`
    (or direct annotation) validating the authenticated user payload into `schema_cls`.
    """

    def _typed_extractor(context: ExecutionContext) -> TModel:
        raw_user = _extract_required_user(context)
        if isinstance(raw_user, schema_cls):
            return raw_user
        return schema_cls.model_validate(raw_user, from_attributes=True)

    return ParamResolver(_typed_extractor)


def create_param_decorator(extractor: Callable[[ExecutionContext], Any]) -> Any:
    """Create a custom NestJS-style route parameter annotation resolved after Guards.

    receives the full `ExecutionContext` (including `get_handler()` and `get_class()`).
    """
    return Annotated[Any, ParamResolver(extractor)]
