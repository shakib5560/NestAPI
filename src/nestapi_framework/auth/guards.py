from __future__ import annotations

import hmac
import inspect
from collections.abc import Callable
from typing import Any

from nestapi_framework.common.exceptions import ForbiddenException, UnauthorizedException
from nestapi_framework.common.interfaces import CanActivate, ExecutionContext
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import (
    PolicyHandlerProtocol,
    get_permissions,
    get_policies,
    get_roles,
    is_public,
)


def _extract_user_from_context(context: ExecutionContext) -> Any:
    user = RequestContext.get_user()
    if user is not None:
        return user
    if context.request is not None:
        state = getattr(context.request, "state", None)
        if state is not None:
            return getattr(state, "user", None)
    if context.websocket is not None:
        state = getattr(context.websocket, "state", None)
        if state is not None:
            return getattr(state, "user", None)
    return None


def _extract_field_set(user: Any, plural_key: str, singular_key: str | None = None) -> set[str]:
    values: set[str] = set()
    if isinstance(user, dict):
        raw_plural = user.get(plural_key)
        if isinstance(raw_plural, (list, tuple, set, frozenset)):
            values.update(str(v) for v in raw_plural)
        elif isinstance(raw_plural, str):
            values.add(raw_plural)
        if singular_key and singular_key in user and user[singular_key] is not None:
            values.add(str(user[singular_key]))
    else:
        raw_plural = getattr(user, plural_key, None)
        if isinstance(raw_plural, (list, tuple, set, frozenset)):
            values.update(str(v) for v in raw_plural)
        if singular_key:
            raw_sing = getattr(user, singular_key, None)
            if raw_sing is not None:
                values.add(str(raw_sing))
    return values


@Injectable()
class RolesGuard(CanActivate):
    """Built-in RBAC guard enforcing `@Roles(...)` metadata against the authenticated user."""

    async def can_activate(self, context: ExecutionContext) -> bool:
        if is_public(context.get_handler()) or is_public(context.get_class()):
            return True

        required = get_roles(context.get_handler()) or get_roles(context.get_class())
        if not required:
            return True

        user = _extract_user_from_context(context)
        if user is None:
            raise UnauthorizedException("Authentication required")

        user_roles = _extract_field_set(user, "roles", "role")
        if not any(r in user_roles for r in required):
            raise ForbiddenException(f"Insufficient role. Required one of: {', '.join(required)}")
        return True


@Injectable()
class PermissionsGuard(CanActivate):
    """Fine-grained permission guard enforcing `@Permissions(...)` metadata."""

    async def can_activate(self, context: ExecutionContext) -> bool:
        if is_public(context.get_handler()) or is_public(context.get_class()):
            return True

        required = get_permissions(context.get_handler()) or get_permissions(context.get_class())
        if not required:
            return True

        user = _extract_user_from_context(context)
        if user is None:
            raise UnauthorizedException("Authentication required")

        user_perms = _extract_field_set(user, "permissions", "permission")
        missing = [p for p in required if p not in user_perms]
        if missing:
            raise ForbiddenException(f"Missing required permissions: {', '.join(missing)}")
        return True


@Injectable()
class PoliciesGuard(CanActivate):
    """Attribute-Based Access Control (ABAC) guard evaluating `@CheckPolicies(...)` handlers."""

    async def can_activate(self, context: ExecutionContext) -> bool:
        if is_public(context.get_handler()) or is_public(context.get_class()):
            return True

        policies = (*get_policies(context.get_class()), *get_policies(context.get_handler()))
        if not policies:
            return True

        user = _extract_user_from_context(context)
        ctx_data = RequestContext.current_or_none()

        for policy_spec in policies:
            if isinstance(policy_spec, type):
                if (
                    ctx_data is not None
                    and ctx_data.container is not None
                    and ctx_data.root_module_ref is not None
                ):
                    if policy_spec in ctx_data.root_module_ref.visible_providers:
                        handler_inst = await ctx_data.container.aresolve(
                            policy_spec, ctx_data.root_module_ref
                        )
                    else:
                        handler_inst = await ctx_data.container.ainstantiate_class(
                            policy_spec, ctx_data.root_module_ref
                        )
                else:
                    handler_inst = policy_spec()
                raw = handler_inst.handle(user, context)
            elif isinstance(policy_spec, PolicyHandlerProtocol):
                raw = policy_spec.handle(user, context)
            else:
                raw = policy_spec(user, context)

            allowed = await raw if inspect.isawaitable(raw) else raw
            if not allowed:
                raise ForbiddenException("Policy check failed")

        return True


@Injectable()
class ApiKeyAuthGuard(CanActivate):
    """API-Key guard with automatic OpenAPI `ApiKeyAuth` Swagger UI integration."""

    openapi_security_name = "ApiKeyAuth"
    openapi_security_scheme = {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
    }

    def __init__(
        self,
        expected_key: str | Callable[[str], bool] | None = None,
        *,
        header_name: str = "X-API-Key",
    ) -> None:
        self._expected = expected_key
        self._header_name = header_name

    async def can_activate(self, context: ExecutionContext) -> bool:
        if is_public(context.get_handler()) or is_public(context.get_class()):
            return True

        headers: Any = (
            context.request.headers
            if context.request is not None
            else (context.websocket.headers if context.websocket is not None else {})
        )
        key_val: str | None = headers.get(self._header_name)
        if not key_val:
            raise UnauthorizedException(f"Missing {self._header_name} header")

        if isinstance(self._expected, str):
            if not hmac.compare_digest(key_val, self._expected):
                raise UnauthorizedException("Invalid API key")
        elif callable(self._expected) and not self._expected(key_val):
            raise UnauthorizedException("Invalid API key")

        return True
