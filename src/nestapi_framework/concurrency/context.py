from __future__ import annotations

import asyncio
import inspect
import uuid
from collections import Counter
from collections.abc import Callable
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Send
from starlette.types import Scope as ASGIScope

from nestapi_framework.common.exceptions import NestAPIException


@dataclass(slots=True)
class QueryMetric:
    """Single recorded database query event."""

    query: str
    duration_ms: float
    model: str | None = None
    operation: str | None = None


@dataclass(slots=True)
class QueryMetrics:
    """Aggregated per-request database query metrics."""

    queries: list[QueryMetric] = field(default_factory=list)

    def record(
        self,
        query: str,
        duration_ms: float,
        *,
        model: str | None = None,
        operation: str | None = None,
    ) -> None:
        """Record a single query execution."""
        self.queries.append(
            QueryMetric(query=query, duration_ms=duration_ms, model=model, operation=operation)
        )

    @property
    def total_count(self) -> int:
        """Return total number of queries executed in the current request."""
        return len(self.queries)

    @property
    def total_duration_ms(self) -> float:
        """Return total DB execution time in milliseconds."""
        return sum(q.duration_ms for q in self.queries)

    def duplicate_counts(self, min_count: int = 2) -> dict[str, int]:
        """Return query patterns executed at least `min_count` times."""
        counts = Counter(q.query for q in self.queries)
        return {pattern: count for pattern, count in counts.items() if count >= min_count}


@dataclass(slots=True)
class RequestContextData:
    """Per-request state stored in `contextvars.ContextVar`."""

    request_id: str
    user: Any = None
    tenant_id: str | None = None
    db_transaction: Any = None
    tx_lock: asyncio.Lock | None = None
    tx_savepoint_depth: int = 0
    on_commit_callbacks: list[Callable[[], Any]] = field(default_factory=list)
    query_metrics: QueryMetrics = field(default_factory=QueryMetrics)
    request_cache: dict[Any, Any] = field(default_factory=dict)
    response_headers: dict[str, str] = field(default_factory=dict)
    container: Any = None
    root_module_ref: Any = None


_request_context_var: ContextVar[RequestContextData | None] = ContextVar(
    "nestapi_framework_request_context", default=None
)

_active_app_context: tuple[Any, Any] | None = None


def set_default_app_container(container: Any, root_module_ref: Any) -> None:
    """Register the most recently initialized container/root module for background/direct calls."""
    global _active_app_context
    _active_app_context = (container, root_module_ref)


def get_default_app_container() -> tuple[Any, Any] | None:
    """Return `(container, root_module_ref)` for the active application, if initialized."""
    return _active_app_context


class RequestContext:
    """Async-safe request-scoped context backed by `contextvars.ContextVar`."""

    @staticmethod
    def init(
        request_id: str | None = None,
        *,
        user: Any = None,
        tenant_id: str | None = None,
        container: Any = None,
        root_module_ref: Any = None,
    ) -> Token[RequestContextData | None]:
        """Initialize a new request context for the current async execution flow."""
        if container is None and _active_app_context is not None:
            container, root_module_ref = _active_app_context
        data = RequestContextData(
            request_id=request_id or uuid.uuid4().hex,
            user=user,
            tenant_id=tenant_id,
            container=container,
            root_module_ref=root_module_ref,
        )
        return _request_context_var.set(data)

    @staticmethod
    def reset(token: Token[RequestContextData | None]) -> None:
        """Restore the previous request context using the token from `init()`."""
        _request_context_var.reset(token)

    @staticmethod
    def current_or_none() -> RequestContextData | None:
        """Return the active `RequestContextData` or None if outside a request."""
        return _request_context_var.get()

    @staticmethod
    def current() -> RequestContextData:
        """Return the active `RequestContextData`, raising if uninitialized."""
        data = _request_context_var.get()
        if data is None:
            raise NestAPIException(
                "RequestContext is not active in the current async execution context."
            )
        return data

    @staticmethod
    def get_request_id() -> str | None:
        """Return the current request ID, or None if outside a request."""
        data = _request_context_var.get()
        return data.request_id if data is not None else None

    @staticmethod
    def get_user() -> Any:
        """Return the authenticated user stored on the current request context."""
        data = _request_context_var.get()
        return data.user if data is not None else None

    @staticmethod
    def set_user(user: Any) -> None:
        """Attach a user object to the current request context (if active)."""
        data = _request_context_var.get()
        if data is not None:
            data.user = user

    @staticmethod
    def get_tenant_id() -> str | None:
        """Return the active tenant identifier for multi-tenant scoping."""
        data = _request_context_var.get()
        return data.tenant_id if data is not None else None

    @staticmethod
    def set_tenant_id(tenant_id: str | None) -> None:
        """Attach a tenant identifier to the active request context."""
        data = _request_context_var.get()
        if data is not None:
            data.tenant_id = tenant_id

    @staticmethod
    def get_request_cache() -> dict[Any, Any] | None:
        """Return the unified per-request DI instance cache if a request context is active."""
        data = _request_context_var.get()
        return data.request_cache if data is not None else None

    @staticmethod
    def set_response_header(name: str, value: str) -> None:
        """Queue an HTTP response header to be emitted at the ASGI `http.response.start` phase."""
        data = _request_context_var.get()
        if data is not None:
            data.response_headers[name] = value

    @staticmethod
    def get_transaction() -> Any:
        """Return the active Prisma transaction client, if any."""
        data = _request_context_var.get()
        return data.db_transaction if data is not None else None

    @staticmethod
    def set_transaction(tx: Any, *, lock: asyncio.Lock | None = None) -> Any:
        """Set the active Prisma transaction client and return the previous one."""
        ctx = RequestContext.current()
        prev = ctx.db_transaction
        ctx.db_transaction = tx
        ctx.tx_lock = lock if tx is not None else None
        return prev

    @staticmethod
    def get_transaction_lock() -> asyncio.Lock | None:
        """Return the `asyncio.Lock` guarding concurrent access to an active transaction client."""
        data = _request_context_var.get()
        return data.tx_lock if data is not None else None

    @staticmethod
    def on_transaction_commit(callback: Callable[[], Any]) -> None:
        """Register a callback executed after the outermost active `@Transactional()` commits.

        If no transaction is currently active, schedules or invokes immediately when awaited via
        `flush_commit_callbacks()`, or registers on the active context.
        """
        data = _request_context_var.get()
        if data is not None and data.db_transaction is not None:
            data.on_commit_callbacks.append(callback)
            return
        res = callback()
        if inspect.isawaitable(res):
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(res)  # type: ignore[arg-type]
            except RuntimeError:
                pass

    @staticmethod
    async def flush_commit_callbacks() -> None:
        """Execute and clear all queued post-commit callbacks on the current context."""
        data = _request_context_var.get()
        if data is None or not data.on_commit_callbacks:
            return
        callbacks = list(data.on_commit_callbacks)
        data.on_commit_callbacks.clear()
        for cb in callbacks:
            res = cb()
            if inspect.isawaitable(res):
                await res

    @staticmethod
    def discard_commit_callbacks() -> None:
        """Clear queued post-commit callbacks when an outer transaction rolls back."""
        data = _request_context_var.get()
        if data is not None:
            data.on_commit_callbacks.clear()

    @staticmethod
    def get_query_metrics() -> QueryMetrics | None:
        """Return per-request `QueryMetrics` if a request context is active."""
        data = _request_context_var.get()
        return data.query_metrics if data is not None else None


class RequestContextMiddleware:
    """Pure ASGI middleware that initializes and cleans up `RequestContext` per HTTP/WS request."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        container: Any = None,
        root_module_ref: Any = None,
    ) -> None:
        self._app = app
        self._container = container
        self._root_module_ref = root_module_ref

    async def __call__(self, scope: ASGIScope, receive: Receive, send: Send) -> None:
        scope_type = scope["type"]
        if scope_type not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return

        request_id: str | None = None
        tenant_id: str | None = None
        for raw_key, raw_val in scope.get("headers", ()):
            lower_key = raw_key.lower()
            if lower_key == b"x-request-id":
                request_id = raw_val.decode("latin-1")
            elif lower_key == b"x-tenant-id":
                tenant_id = raw_val.decode("latin-1")

        resolved_id = request_id or uuid.uuid4().hex
        token = RequestContext.init(
            request_id=resolved_id,
            tenant_id=tenant_id,
            container=self._container,
            root_module_ref=self._root_module_ref,
        )

        if scope_type == "websocket":
            try:
                await self._app(scope, receive, send)
            finally:
                RequestContext.reset(token)
            return

        async def send_with_context_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing_lower = {k.lower() for k, _ in headers}
                if b"x-request-id" not in existing_lower:
                    headers.append((b"x-request-id", resolved_id.encode("latin-1")))
                    existing_lower.add(b"x-request-id")

                ctx_data = _request_context_var.get()
                if ctx_data is not None and ctx_data.response_headers:
                    for h_name, h_val in ctx_data.response_headers.items():
                        h_bytes = h_name.lower().encode("latin-1")
                        if h_bytes not in existing_lower:
                            headers.append((h_name.encode("latin-1"), h_val.encode("latin-1")))
                            existing_lower.add(h_bytes)
                message["headers"] = headers
            await send(message)

        try:
            await self._app(scope, receive, send_with_context_headers)
        finally:
            RequestContext.reset(token)
