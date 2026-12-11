from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request, Response
from fastapi.responses import StreamingResponse
from starlette.types import ASGIApp, Message, Receive, Send
from starlette.types import Scope as ASGIScope

from nestapi_framework.common.interfaces import (
    MiddlewareConfig,
    MiddlewareSpec,
    NestMiddleware,
    PureASGIMiddleware,
)
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.core.container import DIContainer
from nestapi_framework.core.module_loader import ModuleRef
from nestapi_framework.decorators.app import get_app_metadata
from nestapi_framework.decorators.controller import get_controller_metadata


def _split_segments(path: str) -> list[str]:
    return [seg for seg in path.strip("/").split("/") if seg]


@dataclass(slots=True)
class _TrieNode:
    children: dict[str, _TrieNode] = field(default_factory=dict)
    is_prefix_match: bool = False


class RadixPrefixTrie:
    """Segment-aware prefix trie matching URL paths in `O(depth)` segment lookups."""

    def __init__(self) -> None:
        self._root = _TrieNode()

    def insert(self, prefix: str) -> None:
        """Insert a path prefix (`'*'` or `'/'` matches all paths)."""
        if not prefix or prefix in ("*", "/"):
            self._root.is_prefix_match = True
            return
        node = self._root
        for seg in _split_segments(prefix):
            child = node.children.get(seg)
            if child is None:
                child = _TrieNode()
                node.children[seg] = child
            node = child
        node.is_prefix_match = True

    def matches(self, path: str) -> bool:
        """Return `True` if `path` matches any inserted segment prefix."""
        node = self._root
        if node.is_prefix_match:
            return True
        for seg in _split_segments(path):
            child = node.children.get(seg)
            if child is None:
                return False
            node = child
            if node.is_prefix_match:
                return True
        return node.is_prefix_match


def _resolve_middleware_prefixes(
    routes: list[str | type[Any]],
    mod_ref: ModuleRef,
    api_prefix: str = "",
    default_version: str | None = None,
) -> list[str]:
    if not routes:
        return ["/"]
    app_meta = get_app_metadata(mod_ref.module_cls)
    app_prefix = app_meta.prefix if app_meta else ""
    app_version = app_meta.version if app_meta else None

    prefixes: list[str] = []
    for route in routes:
        if isinstance(route, str):
            if route == "*":
                prefixes.append("/")
            else:
                prefixes.append("/" + route.lstrip("/") if route else "/")
        elif isinstance(route, type):
            ctrl_meta = get_controller_metadata(route)
            if ctrl_meta is not None:
                ver = ctrl_meta.version or app_version or default_version
                ver_seg = f"/v{ver}" if ver else ""
                composed = f"{api_prefix}{ver_seg}{app_prefix}{ctrl_meta.prefix}"
                prefixes.append(composed or "/")
    return prefixes or ["/"]


@dataclass(slots=True)
class CompiledMiddlewareRule:
    """Boot-compiled middleware dispatch entry."""

    spec: MiddlewareSpec
    module_ref: ModuleRef
    include_trie: RadixPrefixTrie
    exclude_trie: RadixPrefixTrie | None
    methods: frozenset[str] | None
    is_pure_asgi: bool
    is_singleton_safe: bool
    is_async_di: bool
    cached_singleton: Any = None

    def matches(self, path: str, method: str) -> bool:
        if self.methods is not None and method not in self.methods:
            return False
        if self.exclude_trie is not None and self.exclude_trie.matches(path):
            return False
        return self.include_trie.matches(path)


async def _resolve_mw_instance(
    rule: CompiledMiddlewareRule,
    container: DIContainer,
    request_cache: dict[Any, Any],
) -> Any:
    if rule.cached_singleton is not None:
        return rule.cached_singleton

    spec = rule.spec
    if not isinstance(spec, type):
        rule.cached_singleton = spec
        return spec

    if rule.is_singleton_safe:
        if spec in rule.module_ref.visible_providers:
            inst = (
                await container.aresolve(spec, rule.module_ref, request_cache=request_cache)
                if rule.is_async_di
                else container.resolve(spec, rule.module_ref, request_cache=request_cache)
            )
        else:
            inst = (
                await container.aget_or_create_singleton_component(spec, rule.module_ref)
                if rule.is_async_di
                else container.get_or_create_singleton_component(spec, rule.module_ref)
            )
        rule.cached_singleton = inst
        return inst

    if spec in rule.module_ref.visible_providers:
        return (
            await container.aresolve(spec, rule.module_ref, request_cache=request_cache)
            if rule.is_async_di
            else container.resolve(spec, rule.module_ref, request_cache=request_cache)
        )
    return (
        await container.ainstantiate_class(spec, rule.module_ref, request_cache=request_cache)
        if rule.is_async_di
        else container.instantiate_class(spec, rule.module_ref, request_cache=request_cache)
    )


def compile_middleware_rules(
    modules: list[ModuleRef],
    *,
    api_prefix: str = "",
    default_version: str | None = None,
) -> list[CompiledMiddlewareRule]:
    """Compile all module `MiddlewareConsumer` configs into `CompiledMiddlewareRule`s."""
    rules: list[CompiledMiddlewareRule] = []
    for mod_ref in modules:
        for cfg in mod_ref.middleware_consumer.configs:
            rules.extend(
                _compile_single_config(
                    cfg,
                    mod_ref,
                    api_prefix=api_prefix,
                    default_version=default_version,
                )
            )
    return rules


def _compile_single_config(
    cfg: MiddlewareConfig,
    mod_ref: ModuleRef,
    *,
    api_prefix: str = "",
    default_version: str | None = None,
) -> list[CompiledMiddlewareRule]:
    from nestapi_framework.common.enums import Scope

    include_trie = RadixPrefixTrie()
    for prefix in _resolve_middleware_prefixes(
        cfg.routes,
        mod_ref,
        api_prefix=api_prefix,
        default_version=default_version,
    ):
        include_trie.insert(prefix)

    exclude_trie: RadixPrefixTrie | None = None
    if cfg.excluded_routes:
        exclude_trie = RadixPrefixTrie()
        for ex in cfg.excluded_routes:
            exclude_trie.insert(ex)

    methods = frozenset(cfg.methods) if cfg.methods else None

    compiled: list[CompiledMiddlewareRule] = []
    for spec in cfg.middlewares:
        if isinstance(spec, type):
            is_pure = issubclass(spec, PureASGIMiddleware)
            if spec in mod_ref.visible_providers:
                b = mod_ref.visible_providers[spec]
                is_singleton_safe = b.effective_scope == Scope.SINGLETON
                is_async_di = b.is_async
            else:
                plan = mod_ref.get_or_compile_plan(spec)
                is_singleton_safe = plan.is_singleton_safe
                is_async_di = plan.is_async
            cached_inst = None
        else:
            is_pure = isinstance(spec, PureASGIMiddleware)
            is_singleton_safe = True
            is_async_di = False
            cached_inst = spec

        compiled.append(
            CompiledMiddlewareRule(
                spec=spec,
                module_ref=mod_ref,
                include_trie=include_trie,
                exclude_trie=exclude_trie,
                methods=methods,
                is_pure_asgi=is_pure,
                is_singleton_safe=is_singleton_safe,
                is_async_di=is_async_di,
                cached_singleton=cached_inst,
            )
        )
    return compiled


class PureASGIMiddlewareEngine:
    """Single-task pure-ASGI middleware execution engine replacing Starlette `BaseHTTPMiddleware`.

    - Zero overhead on unmatched routes (`O(depth)` trie check -> direct ASGI pass-through).
    - Shares unified `RequestContext` `request_cache` across Middleware, Guards, and Controllers.
    - Executes `NestMiddleware.use(request, call_next)` in the same `asyncio.Task` for standard
      endpoints (preserving `ContextVar` mutations with zero `anyio` stream/task overhead), while
      automatically streaming `@Sse` / `text/event-stream` responses incrementally.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        container: DIContainer,
        rules: list[CompiledMiddlewareRule],
        streaming_paths: set[str] | None = None,
    ) -> None:
        self._app = app
        self._container = container
        self._rules = rules
        self._streaming_paths = streaming_paths if streaming_paths is not None else set()

    async def __call__(self, scope: ASGIScope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._rules:
            await self._app(scope, receive, send)
            return

        path: str = scope.get("path", "/")
        method: str = scope.get("method", "GET")
        matched = [r for r in self._rules if r.matches(path, method)]
        if not matched:
            await self._app(scope, receive, send)
            return

        req_cache = RequestContext.get_request_cache()
        if req_cache is None:
            req_cache = {}

        is_sse_stream = path in self._streaming_paths or any(
            k.lower() == b"accept" and b"text/event-stream" in v.lower()
            for k, v in scope.get("headers", ())
        )

        next_app: ASGIApp = self._app
        for rule in reversed(matched):
            if rule.is_pure_asgi:
                next_app = self._wrap_pure_asgi(rule, next_app, req_cache)
            else:
                next_app = self._wrap_nest_middleware(
                    rule,
                    next_app,
                    req_cache,
                    is_sse_stream=is_sse_stream,
                )

        await next_app(scope, receive, send)

    def _wrap_pure_asgi(
        self,
        rule: CompiledMiddlewareRule,
        downstream: ASGIApp,
        req_cache: dict[Any, Any],
    ) -> ASGIApp:
        container = self._container

        async def asgi_layer(scope: ASGIScope, receive: Receive, send: Send) -> None:
            mw: PureASGIMiddleware = await _resolve_mw_instance(rule, container, req_cache)
            await mw(scope, receive, send, downstream)

        return asgi_layer

    def _wrap_nest_middleware(
        self,
        rule: CompiledMiddlewareRule,
        downstream: ASGIApp,
        req_cache: dict[Any, Any],
        *,
        is_sse_stream: bool,
    ) -> ASGIApp:
        container = self._container

        async def http_layer(scope: ASGIScope, receive: Receive, send: Send) -> None:
            mw: NestMiddleware = await _resolve_mw_instance(rule, container, req_cache)

            buffered_chunks: list[Message] = []
            body_exhausted = False

            async def replayable_receive() -> Message:
                nonlocal body_exhausted
                if hasattr(request, "_body"):
                    cached_body: bytes = request._body
                    if not body_exhausted:
                        body_exhausted = True
                        return {
                            "type": "http.request",
                            "body": cached_body,
                            "more_body": False,
                        }
                    return await receive()
                if buffered_chunks:
                    return buffered_chunks.pop(0)
                return await receive()

            request = Request(scope, receive=receive)

            if is_sse_stream:
                await _execute_streaming_nest_mw(
                    mw, request, scope, replayable_receive, send, downstream
                )
                return

            status_code = 200
            raw_headers: list[tuple[bytes, bytes]] = []
            body_parts: list[bytes] = []

            async def capture_send(message: Message) -> None:
                nonlocal status_code, raw_headers
                msg_type = message["type"]
                if msg_type == "http.response.start":
                    status_code = message.get("status", 200)
                    raw_headers = list(message.get("headers", []))
                elif msg_type == "http.response.body":
                    chunk = message.get("body", b"")
                    if chunk:
                        body_parts.append(chunk)

            async def call_next(_req: Request) -> Response:
                await downstream(scope, replayable_receive, capture_send)
                resp = Response(content=b"".join(body_parts), status_code=status_code)
                resp.raw_headers = list(raw_headers)
                return resp

            raw_result = mw.use(request, call_next)
            final_response: Response = (
                await raw_result if inspect.isawaitable(raw_result) else raw_result
            )
            await final_response(scope, replayable_receive, send)

        return http_layer


async def _execute_streaming_nest_mw(
    mw: NestMiddleware,
    request: Request,
    scope: ASGIScope,
    receive: Receive,
    send: Send,
    downstream: ASGIApp,
) -> None:
    """Streaming-safe `call_next` bridge for `@Sse` / `text/event-stream` endpoints."""
    loop = asyncio.get_running_loop()
    started_fut: asyncio.Future[tuple[int, list[tuple[bytes, bytes]]]] = loop.create_future()
    chunk_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=32)

    async def stream_send(message: Message) -> None:
        msg_type = message["type"]
        if msg_type == "http.response.start":
            if not started_fut.done():
                started_fut.set_result(
                    (message.get("status", 200), list(message.get("headers", [])))
                )
        elif msg_type == "http.response.body":
            chunk = message.get("body", b"")
            if chunk:
                await chunk_queue.put(chunk)
            if not message.get("more_body", False):
                await chunk_queue.put(None)

    async def run_downstream() -> None:
        try:
            await downstream(scope, receive, stream_send)
        except Exception as exc:
            if not started_fut.done():
                started_fut.set_exception(exc)
            else:
                await chunk_queue.put(None)
                raise
        finally:
            if started_fut.done() and not started_fut.cancelled():
                await chunk_queue.put(None)

    async def call_next(_req: Request) -> Response:
        task = loop.create_task(run_downstream())
        status_code, raw_headers = await started_fut

        async def body_iter() -> Any:
            try:
                while True:
                    item = await chunk_queue.get()
                    if item is None:
                        break
                    yield item
            finally:
                if not task.done():
                    task.cancel()

        resp = StreamingResponse(body_iter(), status_code=status_code)
        resp.raw_headers = list(raw_headers)
        return resp

    raw_result = mw.use(request, call_next)
    final_response: Response = await raw_result if inspect.isawaitable(raw_result) else raw_result
    await final_response(scope, receive, send)
