from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import TooManyRequestsException
from nestapi_framework.common.interfaces import CanActivate, ExecutionContext, ValueProvider
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import SetMetadata, get_custom_metadata
from nestapi_framework.decorators.module import Global, Module

T = TypeVar("T")

THROTTLE_METADATA_KEY = "nestapi_throttle"
SKIP_THROTTLE_METADATA_KEY = "nestapi_skip_throttle"


@dataclass(frozen=True, slots=True)
class ThrottleRule:
    """Rate-limit parameters (`limit` requests per `window` seconds, keyed by `key_by`)."""

    limit: int = 100
    window: float = 60.0
    key_by: str = "ip"


def Throttle(
    limit: int,
    window: float = 60.0,
    *,
    key_by: str = "ip",
) -> Callable[[T], T]:
    """Attach a sliding-window rate-limit rule to a controller class or route method."""
    return SetMetadata(
        THROTTLE_METADATA_KEY,
        ThrottleRule(limit=limit, window=window, key_by=key_by),
    )


def SkipThrottle() -> Callable[[T], T]:
    """Bypass `ThrottlerGuard` on a specific controller class or route method."""
    return SetMetadata(SKIP_THROTTLE_METADATA_KEY, True)


@Injectable(scope=Scope.SINGLETON)
class ThrottlerService:
    """`O(1)` amortized sliding-window rate-limit counter."""

    def __init__(self, default_rule: ThrottleRule | None = None) -> None:
        self.default_rule = default_rule or ThrottleRule()
        self._buckets: dict[str, deque[float]] = {}
        self._ops = 0

    def check_rate_limit(
        self,
        bucket_key: str,
        rule: ThrottleRule | None = None,
    ) -> tuple[bool, int, int]:
        """Evaluate rate limit for `bucket_key`.

        Returns `(allowed, remaining, retry_after_seconds)`.
        """
        active_rule = rule or self.default_rule
        now = time.monotonic()
        cutoff = now - active_rule.window

        self._ops += 1
        if self._ops >= 2048:
            self._ops = 0
            self._gc(now, active_rule.window)

        q = self._buckets.setdefault(bucket_key, deque())
        while q and q[0] <= cutoff:
            q.popleft()

        if len(q) >= active_rule.limit:
            oldest = q[0]
            retry_after = max(1, math.ceil((oldest + active_rule.window) - now))
            return False, 0, retry_after

        q.append(now)
        remaining = max(0, active_rule.limit - len(q))
        reset_secs = max(1, math.ceil((q[0] + active_rule.window) - now))
        return True, remaining, reset_secs

    def _gc(self, now: float, default_window: float) -> None:
        stale = [
            k
            for k, q in self._buckets.items()
            if not q or (now - q[-1]) > max(default_window, 300.0)
        ]
        for k in stale:
            self._buckets.pop(k, None)


def _extract_throttle_identity(context: ExecutionContext, key_by: str) -> str:
    if key_by == "user":
        user = RequestContext.get_user()
        if isinstance(user, dict) and "sub" in user:
            return f"user:{user['sub']}"
        if user is not None:
            return f"user:{getattr(user, 'id', repr(user))}"
    if key_by == "tenant":
        tid = RequestContext.get_tenant_id()
        if tid:
            return f"tenant:{tid}"
    if context.request is not None:
        req = context.get_request()
        if key_by == "api_key":
            ak = req.headers.get("X-API-Key")
            if ak:
                return f"apikey:{ak}"
        fwd = req.headers.get("X-Forwarded-For")
        if fwd:
            return f"ip:{fwd.split(',')[0].strip()}"
        if req.client is not None:
            return f"ip:{req.client.host}"
    return "ip:127.0.0.1"


@Injectable()
class ThrottlerGuard(CanActivate):
    """Guard enforcing `@Throttle(...)` or `ThrottlerModule` sliding-window rate limits."""

    def __init__(self, throttler: ThrottlerService | None = None) -> None:
        self._throttler = throttler or ThrottlerService()

    async def can_activate(self, context: ExecutionContext) -> bool:
        handler = context.get_handler()
        cls = context.get_class()
        if get_custom_metadata(SKIP_THROTTLE_METADATA_KEY, handler, False) or get_custom_metadata(
            SKIP_THROTTLE_METADATA_KEY, cls, False
        ):
            return True

        rule: ThrottleRule = (
            get_custom_metadata(THROTTLE_METADATA_KEY, handler)
            or get_custom_metadata(THROTTLE_METADATA_KEY, cls)
            or self._throttler.default_rule
        )

        identity = _extract_throttle_identity(context, rule.key_by)
        route_id = f"{cls.__name__}.{getattr(handler, '__name__', 'route')}"
        bucket_key = f"{route_id}:{identity}"

        allowed, remaining, reset_or_retry = self._throttler.check_rate_limit(bucket_key, rule)
        RequestContext.set_response_header("X-RateLimit-Limit", str(rule.limit))
        RequestContext.set_response_header("X-RateLimit-Remaining", str(remaining))
        RequestContext.set_response_header("X-RateLimit-Reset", str(reset_or_retry))

        if not allowed:
            raise TooManyRequestsException(
                f"Rate limit exceeded ({rule.limit} requests per {int(rule.window)}s)",
                retry_after=reset_or_retry,
            )
        return True


class ThrottlerModule:
    """Dynamic module providing `ThrottlerService` and `ThrottlerGuard`."""

    @classmethod
    def for_root(
        cls,
        *,
        limit: int = 100,
        window: float = 60.0,
        key_by: str = "ip",
        is_global: bool = True,
    ) -> type[Any]:
        svc = ThrottlerService(ThrottleRule(limit=limit, window=window, key_by=key_by))

        @Module(
            providers=[
                ValueProvider(provide=ThrottlerService, use_value=svc),
                ThrottlerGuard,
            ],
            exports=[ThrottlerService, ThrottlerGuard],
        )
        class _ThrottlerDynamicModule:
            pass

        _ThrottlerDynamicModule.__name__ = "ThrottlerDynamicModule"
        if is_global:
            Global()(_ThrottlerDynamicModule)
        return _ThrottlerDynamicModule
