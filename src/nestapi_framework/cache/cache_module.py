from __future__ import annotations

import asyncio
import functools
import inspect
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, ParamSpec, Protocol, TypeVar

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.interfaces import (
    CallHandler,
    ExecutionContext,
    FactoryProvider,
    Interceptor,
    ValueProvider,
)
from nestapi_framework.concurrency.context import RequestContext, get_default_app_container
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import UseInterceptors
from nestapi_framework.decorators.module import Global, Module

P = ParamSpec("P")
R = TypeVar("R")

_CACHE_MISS = object()


class CacheBackend(Protocol):
    """Pluggable async cache backend protocol (In-Memory LRU/TTL, Redis, Memcached)."""

    async def get(self, key: str) -> Any: ...

    async def set(
        self,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        tags: Sequence[str] = (),
    ) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def delete_by_tag(self, tag: str) -> int: ...

    async def clear(self) -> None: ...


class InMemoryCacheBackend:
    """High-speed `O(1)` in-memory LRU + TTL cache backend with `O(T)` tag eviction."""

    def __init__(self, *, max_size: int = 10_000, default_ttl: float | None = 300.0) -> None:
        self._max_size = max(1, max_size)
        self._default_ttl = default_ttl
        self._store: OrderedDict[str, tuple[Any, float | None]] = OrderedDict()
        self._tags: dict[str, set[str]] = {}

    async def get(self, key: str) -> Any:
        entry = self._store.get(key)
        if entry is None:
            return _CACHE_MISS
        value, expires_at = entry
        if expires_at is not None and time.monotonic() > expires_at:
            self._remove_key(key)
            return _CACHE_MISS
        self._store.move_to_end(key)
        return value

    async def set(
        self,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        tags: Sequence[str] = (),
    ) -> None:
        effective_ttl = self._default_ttl if ttl is None else ttl
        expires_at = (
            (time.monotonic() + effective_ttl)
            if (effective_ttl is not None and effective_ttl > 0)
            else None
        )
        if key in self._store:
            self._store.move_to_end(key)
        self._store[key] = (value, expires_at)
        for tag in tags:
            self._tags.setdefault(tag, set()).add(key)

        while len(self._store) > self._max_size:
            oldest_key, _ = self._store.popitem(last=False)
            for tag_set in self._tags.values():
                tag_set.discard(oldest_key)

    async def delete(self, key: str) -> None:
        self._remove_key(key)

    async def delete_by_tag(self, tag: str) -> int:
        keys = self._tags.pop(tag, set())
        removed = 0
        for k in keys:
            if k in self._store:
                self._store.pop(k, None)
                removed += 1
        return removed

    async def clear(self) -> None:
        self._store.clear()
        self._tags.clear()

    def _remove_key(self, key: str) -> None:
        self._store.pop(key, None)
        for tag_set in self._tags.values():
            tag_set.discard(key)


@Injectable(scope=Scope.SINGLETON)
class CacheService:
    """Application cache service with Singleflight request coalescing against DB stampedes."""

    def __init__(self, backend: CacheBackend | None = None) -> None:
        self._backend: CacheBackend = backend or InMemoryCacheBackend()
        self._inflight: dict[str, asyncio.Future[Any]] = {}

    @property
    def is_miss_sentinel(self) -> Any:
        return _CACHE_MISS

    async def get(self, key: str, default: Any = None) -> Any:
        val = await self._backend.get(key)
        return default if val is _CACHE_MISS else val

    async def get_raw(self, key: str) -> Any:
        return await self._backend.get(key)

    async def set(
        self,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        tags: Sequence[str] = (),
    ) -> None:
        await self._backend.set(key, value, ttl=ttl, tags=tags)

    async def delete(self, key: str) -> None:
        await self._backend.delete(key)

    async def invalidate_tags(self, *tags: str) -> int:
        total = 0
        for tag in tags:
            total += await self._backend.delete_by_tag(tag)
        return total

    async def clear(self) -> None:
        await self._backend.clear()

    async def get_or_set(
        self,
        key: str,
        loader: Callable[[], Awaitable[R] | R],
        *,
        ttl: float | None = None,
        tags: Sequence[str] = (),
    ) -> R:
        """Fetch `key` from cache, or coalesce concurrent misses into a single `loader()` call."""
        cached = await self._backend.get(key)
        if cached is not _CACHE_MISS:
            res_hit: R = cached
            return res_hit

        existing_fut = self._inflight.get(key)
        if existing_fut is not None:
            coalesced: R = await asyncio.shield(existing_fut)
            return coalesced

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._inflight[key] = fut

        try:
            raw = loader()
            computed: R = await raw if inspect.isawaitable(raw) else raw
            await self._backend.set(key, computed, ttl=ttl, tags=tags)
            if not fut.done():
                fut.set_result(computed)
            return computed
        except Exception as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            self._inflight.pop(key, None)


_latest_cache_service: CacheService | None = None


def _resolve_cache_service(instance: Any = None) -> CacheService:
    global _latest_cache_service
    if instance is not None:
        for val in getattr(instance, "__dict__", {}).values():
            if isinstance(val, CacheService):
                return val

    ctx = RequestContext.current_or_none()
    if ctx is not None and ctx.container is not None and ctx.root_module_ref is not None:
        try:
            svc = ctx.container.resolve(CacheService, ctx.root_module_ref)
            if isinstance(svc, CacheService):
                return svc
        except Exception:
            pass

    default_ctx = get_default_app_container()
    if default_ctx is not None:
        container, root_ref = default_ctx
        try:
            svc = container.resolve(CacheService, root_ref)
            if isinstance(svc, CacheService):
                return svc
        except Exception:
            pass

    if _latest_cache_service is None:
        _latest_cache_service = CacheService()
    return _latest_cache_service


def _build_cache_key(
    key_template: str | None,
    qualname: str,
    sig: inspect.Signature,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> str:
    bound = sig.bind_partial(*args, **kwargs)
    bound.apply_defaults()
    params = dict(bound.arguments)
    params.pop("self", None)
    params.pop("cls", None)

    if key_template:
        try:
            return key_template.format(**params)
        except KeyError:
            pass
    parts = [f"{k}={params[k]!r}" for k in sorted(params)]
    return f"{qualname}:{'|'.join(parts)}"


def Cacheable(
    *,
    ttl: float | None = 60.0,
    key: str | None = None,
    tags: Sequence[str] = (),
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Declaratively cache an async service or controller method with Singleflight coalescing."""

    def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        sig = inspect.signature(func)
        qualname = func.__qualname__

        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            instance = args[0] if args else None
            cache_svc = _resolve_cache_service(instance)
            resolved_key = _build_cache_key(key, qualname, sig, args, kwargs)
            return await cache_svc.get_or_set(
                resolved_key,
                lambda: func(*args, **kwargs),
                ttl=ttl,
                tags=tags,
            )

        return wrapper

    return decorator


def CacheEvict(
    *,
    keys: Sequence[str] = (),
    tags: Sequence[str] = (),
    all_entries: bool = False,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Evict cache keys or tags after an async mutation method completes."""

    def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        sig = inspect.signature(func)
        qualname = func.__qualname__

        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            result = await func(*args, **kwargs)
            instance = args[0] if args else None
            cache_svc = _resolve_cache_service(instance)

            if all_entries:
                await cache_svc.clear()
                return result
            if tags:
                await cache_svc.invalidate_tags(*tags)
            for key_tpl in keys:
                resolved_key = _build_cache_key(key_tpl, qualname, sig, args, kwargs)
                await cache_svc.delete(resolved_key)
            return result

        return wrapper

    return decorator


class IdempotencyInterceptor(Interceptor):
    """Interceptor enforcing exact-once execution via the `Idempotency-Key` HTTP header."""

    def __init__(
        self,
        *,
        ttl: float = 3600.0,
        header_name: str = "Idempotency-Key",
    ) -> None:
        self._ttl = ttl
        self._header_name = header_name

    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        if context.request is None:
            return await next_handler.handle()

        req = context.get_request()
        idem_key = req.headers.get(self._header_name)
        if not idem_key:
            return await next_handler.handle()

        cache_svc = _resolve_cache_service()
        storage_key = f"idempotency:{req.method}:{req.url.path}:{idem_key}"
        existing = await cache_svc.get_raw(storage_key)
        if existing is not _CACHE_MISS:
            RequestContext.set_response_header("X-Idempotent-Replayed", "true")
            return existing

        replayed = True

        async def _compute() -> Any:
            nonlocal replayed
            replayed = False
            return await next_handler.handle()

        result = await cache_svc.get_or_set(storage_key, _compute, ttl=self._ttl)
        if replayed:
            RequestContext.set_response_header("X-Idempotent-Replayed", "true")
        return result


def Idempotent(
    *,
    ttl: float = 3600.0,
    header_name: str = "Idempotency-Key",
) -> Callable[[Any], Any]:
    """Attach `IdempotencyInterceptor` to a mutating controller or route handler."""
    return UseInterceptors(IdempotencyInterceptor(ttl=ttl, header_name=header_name))


class CacheModule:
    """Dynamic module providing `CacheService` application-wide."""

    @classmethod
    def for_root(
        cls,
        *,
        backend: CacheBackend | None = None,
        max_size: int = 10_000,
        default_ttl: float | None = 300.0,
        is_global: bool = True,
    ) -> type[Any]:
        global _latest_cache_service
        resolved_backend = backend or InMemoryCacheBackend(
            max_size=max_size,
            default_ttl=default_ttl,
        )
        svc = CacheService(backend=resolved_backend)
        _latest_cache_service = svc

        @Module(
            providers=[ValueProvider(provide=CacheService, use_value=svc)],
            exports=[CacheService],
        )
        class _CacheDynamicModule:
            pass

        _CacheDynamicModule.__name__ = "CacheDynamicModule"
        if is_global:
            Global()(_CacheDynamicModule)
        return _CacheDynamicModule

    @classmethod
    def for_root_async(
        cls,
        *,
        use_factory: Callable[..., CacheService | CacheBackend],
        imports: Sequence[Any] = (),
        inject: Sequence[Any] = (),
        is_global: bool = True,
    ) -> type[Any]:
        async def _factory(*deps: Any) -> CacheService:
            global _latest_cache_service
            raw = use_factory(*deps)
            res = await raw if inspect.isawaitable(raw) else raw
            svc = res if isinstance(res, CacheService) else CacheService(backend=res)
            _latest_cache_service = svc
            return svc

        @Module(
            imports=imports,
            providers=[
                FactoryProvider(
                    provide=CacheService,
                    use_factory=_factory,
                    inject=inject,
                )
            ],
            exports=[CacheService],
        )
        class _CacheAsyncDynamicModule:
            pass

        _CacheAsyncDynamicModule.__name__ = "CacheAsyncDynamicModule"
        if is_global:
            Global()(_CacheAsyncDynamicModule)
        return _CacheAsyncDynamicModule
