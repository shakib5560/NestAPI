from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, Generic, TypeVar

TKey = TypeVar("TKey")
TValue = TypeVar("TValue")


class BaseDataLoader(ABC, Generic[TKey, TValue]):
    """Request-scoped async DataLoader coalescing single-tick loads into bounded batch queries.

    Subclasses should be decorated with `@Injectable(scope=Scope.REQUEST)` so each HTTP
    request receives an isolated batching and caching instance.
    """

    max_batch_size: int = 250
    cache_exceptions: bool = False

    def __init__(
        self,
        *,
        max_batch_size: int | None = None,
        cache_exceptions: bool | None = None,
    ) -> None:
        if max_batch_size is not None:
            self.max_batch_size = max(1, max_batch_size)
        if cache_exceptions is not None:
            self.cache_exceptions = cache_exceptions
        self._cache: dict[TKey, TValue | None] = {}
        self._failed_cache: dict[TKey, Exception] = {}
        self._pending: dict[TKey, asyncio.Future[TValue | None]] = {}
        self._batch_scheduled = False
        self._scheduled_tasks: set[asyncio.Task[Any]] = set()

    @abstractmethod
    async def batch_load_fn(
        self, keys: list[TKey]
    ) -> Sequence[TValue | None] | Mapping[TKey, TValue | None]:
        """Load values for a batch of keys.

        May return either a sequence aligned with `keys` or a mapping from key to value.
        """

    async def load(self, key: TKey) -> TValue | None:
        """Load a single key, coalescing concurrent calls within the same event-loop tick."""
        if key in self._cache:
            return self._cache[key]

        if self.cache_exceptions and key in self._failed_cache:
            raise self._failed_cache[key]

        if key in self._pending:
            return await self._pending[key]

        loop = asyncio.get_running_loop()
        future: asyncio.Future[TValue | None] = loop.create_future()
        self._pending[key] = future

        if not self._batch_scheduled:
            self._batch_scheduled = True
            loop.call_soon(self._schedule_dispatch_task, loop)

        return await future

    def _schedule_dispatch_task(self, loop: asyncio.AbstractEventLoop) -> None:
        task = loop.create_task(self._dispatch_batch())
        self._scheduled_tasks.add(task)
        task.add_done_callback(self._scheduled_tasks.discard)

    async def load_many(self, keys: Sequence[TKey]) -> list[TValue | None]:
        """Load multiple keys concurrently in bounded batches."""
        return list(await asyncio.gather(*(self.load(k) for k in keys)))

    def prime(self, key: TKey, value: TValue | None) -> None:
        """Pre-populate the per-request cache for `key`."""
        self._failed_cache.pop(key, None)
        self._cache[key] = value

    def clear(self, key: TKey) -> None:
        """Evict `key` from the per-request cache."""
        self._cache.pop(key, None)
        self._failed_cache.pop(key, None)

    def clear_all(self) -> None:
        """Clear the entire per-request cache."""
        self._cache.clear()
        self._failed_cache.clear()

    async def _dispatch_batch(self) -> None:
        self._batch_scheduled = False
        batch = self._pending
        self._pending = {}
        if not batch:
            return

        all_keys = list(batch.keys())
        chunk_size = max(1, self.max_batch_size)

        for offset in range(0, len(all_keys), chunk_size):
            chunk_keys = all_keys[offset : offset + chunk_size]
            try:
                raw_results = await self.batch_load_fn(chunk_keys)
                if isinstance(raw_results, Mapping):
                    resolved = [raw_results.get(k) for k in chunk_keys]
                else:
                    if len(raw_results) != len(chunk_keys):
                        raise ValueError(
                            f"{type(self).__name__}.batch_load_fn returned {len(raw_results)} "
                            f"items for {len(chunk_keys)} keys."
                        )
                    resolved = list(raw_results)

                for key, value in zip(chunk_keys, resolved, strict=True):
                    self._cache[key] = value
                    fut = batch[key]
                    if not fut.done():
                        fut.set_result(value)
            except Exception as exc:
                for key in chunk_keys:
                    if self.cache_exceptions:
                        self._failed_cache[key] = exc
                    fut = batch[key]
                    if not fut.done():
                        fut.set_exception(exc)
