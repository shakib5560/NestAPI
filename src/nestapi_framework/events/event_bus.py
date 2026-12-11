from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.lifecycle import OnApplicationBootstrap, OnApplicationShutdown
from nestapi_framework.concurrency.context import RequestContext, get_default_app_container
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module

logger = logging.getLogger("nestapi_framework.events")

F = TypeVar("F", bound=Callable[..., Any])

ON_EVENT_METADATA_KEY = "__nestapi_on_event__"


@dataclass(frozen=True, slots=True)
class EventListenerMetadata:
    """Metadata attached to a service method decorated with `@OnEvent(...)`."""

    event_key: Any
    priority: int = 0
    async_background: bool = False
    after_commit: bool = False


@dataclass(slots=True)
class _BoundEventListener:
    callback: Callable[[Any], Any]
    priority: int
    async_background: bool
    after_commit: bool


def OnEvent(
    event_type_or_name: Any,
    *,
    priority: int = 0,
    async_background: bool = False,
    after_commit: bool = False,
) -> Callable[[F], F]:
    """Subscribe an `@Injectable()` service method to a typed domain event or string topic.

    Args:
        event_type_or_name: Event class (e.g. `UserCreatedEvent`) or string name (`"user.created"`).
        priority: Higher priority handlers run first (`default=0`).
        async_background: When `True`, schedules onto a background task so response latency is 0ms.
        after_commit: When `True` inside `@Transactional()`, defers emission until DB commit.
    """

    def decorator(func: F) -> F:
        existing: list[EventListenerMetadata] = list(getattr(func, ON_EVENT_METADATA_KEY, ()))
        existing.append(
            EventListenerMetadata(
                event_key=event_type_or_name,
                priority=priority,
                async_background=async_background,
                after_commit=after_commit,
            )
        )
        setattr(func, ON_EVENT_METADATA_KEY, tuple(existing))
        return func

    return decorator


@Injectable(scope=Scope.SINGLETON)
class EventBus(OnApplicationBootstrap, OnApplicationShutdown):
    """`O(1)` pre-indexed typed domain signal and event bus."""

    def __init__(self) -> None:
        self._listeners: dict[Any, list[_BoundEventListener]] = {}
        self._discovered_containers: set[int] = set()
        self._background_tasks: set[asyncio.Task[Any]] = set()

    async def on_application_bootstrap(self) -> None:
        self._ensure_discovered()

    async def on_application_shutdown(self) -> None:
        if self._background_tasks:
            await asyncio.gather(*list(self._background_tasks), return_exceptions=True)
            self._background_tasks.clear()

    def subscribe(
        self,
        event_type_or_name: Any,
        callback: Callable[[Any], Any],
        *,
        priority: int = 0,
        async_background: bool = False,
        after_commit: bool = False,
    ) -> None:
        """Programmatically subscribe `callback` to `event_type_or_name`."""
        bucket = self._listeners.setdefault(event_type_or_name, [])
        bucket.append(
            _BoundEventListener(
                callback=callback,
                priority=priority,
                async_background=async_background,
                after_commit=after_commit,
            )
        )
        bucket.sort(key=lambda item: item.priority, reverse=True)

    def _ensure_discovered(self) -> None:
        ctx = get_default_app_container()
        if ctx is None:
            return
        container, root_ref = ctx
        cid = id(container)
        if cid in self._discovered_containers:
            return
        self._discovered_containers.add(cid)

        # Scan all singleton instances already in container + own providers across visible modules
        scanned_instances: set[int] = set()
        for binding, inst in list(container._singletons.items()):
            self._register_instance_listeners(inst, scanned_instances)
            _ = binding

        # Also inspect root module & visible singleton bindings not yet resolved
        for binding in list(root_ref.visible_providers.values()):
            if binding.effective_scope == Scope.SINGLETON and not binding.is_async:
                try:
                    inst = container._resolve_binding_sync(binding, request_cache=None)
                    self._register_instance_listeners(inst, scanned_instances)
                except Exception:
                    pass

    def _register_instance_listeners(self, instance: Any, scanned: set[int]) -> None:
        if instance is None or instance is self or id(instance) in scanned:
            return
        scanned.add(id(instance))
        cls = type(instance)
        for attr_name in dir(cls):
            if attr_name.startswith("__"):
                continue
            raw_attr = getattr(cls, attr_name, None)
            metas: tuple[EventListenerMetadata, ...] = getattr(raw_attr, ON_EVENT_METADATA_KEY, ())
            if not metas:
                continue
            bound_method = getattr(instance, attr_name)
            for meta in metas:
                self.subscribe(
                    meta.event_key,
                    bound_method,
                    priority=meta.priority,
                    async_background=meta.async_background,
                    after_commit=meta.after_commit,
                )

    async def emit(self, event_or_name: Any, payload: Any = None) -> int:
        """Emit a typed event object or `(topic, payload)`; return listener count invoked."""
        self._ensure_discovered()

        if isinstance(event_or_name, str):
            key: Any = event_or_name
            arg = payload
        else:
            key = type(event_or_name)
            arg = event_or_name

        listeners = list(self._listeners.get(key, ()))
        if not listeners:
            return 0

        tx_active = RequestContext.get_transaction() is not None

        for listener in listeners:
            if listener.after_commit and tx_active:

                def _deferred(lst: _BoundEventListener = listener, a: Any = arg) -> Awaitable[None]:
                    return self._dispatch_single(lst, a)

                RequestContext.on_transaction_commit(_deferred)
            else:
                await self._dispatch_single(listener, arg)

        return len(listeners)

    async def _dispatch_single(self, listener: _BoundEventListener, arg: Any) -> None:
        if listener.async_background:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._run_safe(listener.callback, arg))
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
            return

        raw = listener.callback(arg)
        if inspect.isawaitable(raw):
            await raw

    async def _run_safe(self, callback: Callable[[Any], Any], arg: Any) -> None:
        try:
            raw = callback(arg)
            if inspect.isawaitable(raw):
                await raw
        except Exception:
            logger.exception("Unhandled exception in background @OnEvent handler %r", callback)


EventEmitter = EventBus


class EventEmitterModule:
    """Global dynamic module providing `EventBus` / `EventEmitter` across all domain apps."""

    @classmethod
    def for_root(cls, *, is_global: bool = True) -> type[Any]:
        @Module(
            providers=[EventBus],
            exports=[EventBus],
        )
        class _EventEmitterDynamicModule:
            pass

        _EventEmitterDynamicModule.__name__ = "EventEmitterDynamicModule"
        if is_global:
            Global()(_EventEmitterDynamicModule)
        return _EventEmitterDynamicModule
