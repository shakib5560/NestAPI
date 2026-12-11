from __future__ import annotations

import asyncio
import inspect
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.interfaces import FactoryProvider, ValueProvider
from nestapi_framework.common.lifecycle import OnApplicationBootstrap, OnApplicationShutdown
from nestapi_framework.concurrency.context import RequestContext, get_default_app_container
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module

logger = logging.getLogger("nestapi_framework.queues")

T = TypeVar("T", bound=type[Any])
F = TypeVar("F", bound=Callable[..., Any])

PROCESSOR_METADATA_KEY = "__nestapi_queue_processor__"
PROCESS_METADATA_KEY = "__nestapi_queue_process__"


@dataclass(frozen=True, slots=True)
class ProcessorMetadata:
    queue_name: str
    concurrency: int = 4


@dataclass(frozen=True, slots=True)
class ProcessHandlerMetadata:
    job_name: str = "*"
    max_retries: int = 3
    backoff: float = 0.05


@dataclass(slots=True)
class Job:
    """Represents a unit of background work enqueued on `QueueService`."""

    id: str
    queue: str
    name: str
    payload: Any
    attempts: int = 0
    max_retries: int = 3
    status: str = "queued"
    error: str | None = None
    result: Any = None


def Processor(queue_name: str, *, concurrency: int = 4) -> Callable[[T], T]:
    """Mark an `@Injectable` class as a worker processor for `queue_name`."""

    def decorator(cls: T) -> T:
        setattr(
            cls,
            PROCESSOR_METADATA_KEY,
            ProcessorMetadata(queue_name=queue_name, concurrency=max(1, concurrency)),
        )
        return cls

    return decorator


def Process(
    job_name: str = "*",
    *,
    max_retries: int = 3,
    backoff: float = 0.05,
) -> Callable[[F], F]:
    """Bind a `@Processor` method to handle jobs named `job_name` (or `'*'` for all jobs)."""

    def decorator(func: F) -> F:
        setattr(
            func,
            PROCESS_METADATA_KEY,
            ProcessHandlerMetadata(
                job_name=job_name,
                max_retries=max(0, max_retries),
                backoff=max(0.0, backoff),
            ),
        )
        return func

    return decorator


class QueueBackend(Protocol):
    """Pluggable queue backend protocol (In-Memory `asyncio.Queue`, Redis Streams, BullMQ)."""

    async def push(self, job: Job) -> None: ...

    async def pop(self, queue_name: str) -> Job: ...

    def task_done(self, queue_name: str) -> None: ...

    async def join(self, queue_name: str) -> None: ...


class InMemoryQueueBackend:
    """Zero-dependency `asyncio.Queue` backend for single-node dev and testing."""

    def __init__(self) -> None:
        self._queues: dict[str, asyncio.Queue[Job]] = {}

    def _get_queue(self, name: str) -> asyncio.Queue[Job]:
        q = self._queues.get(name)
        if q is None:
            q = asyncio.Queue()
            self._queues[name] = q
        return q

    async def push(self, job: Job) -> None:
        await self._get_queue(job.queue).put(job)

    async def pop(self, queue_name: str) -> Job:
        return await self._get_queue(queue_name).get()

    def task_done(self, queue_name: str) -> None:
        self._get_queue(queue_name).task_done()

    async def join(self, queue_name: str) -> None:
        if queue_name in self._queues:
            await self._queues[queue_name].join()


@dataclass(slots=True)
class _BoundJobHandler:
    callback: Callable[[Job], Any]
    meta: ProcessHandlerMetadata
    accepts_job: bool


@Injectable(scope=Scope.SINGLETON)
class QueueService(OnApplicationBootstrap, OnApplicationShutdown):
    """Async background job queue service with retries, backoff, and dead-letter tracking."""

    def __init__(self, backend: QueueBackend | None = None) -> None:
        self._backend: QueueBackend = backend or InMemoryQueueBackend()
        self._handlers: dict[str, dict[str, _BoundJobHandler]] = {}
        self._concurrency: dict[str, int] = {}
        self._workers: list[asyncio.Task[Any]] = []
        self._delayed_tasks: set[asyncio.Task[Any]] = set()
        self._dead_letters: list[Job] = []
        self._stopped = False

    @property
    def dead_letters(self) -> tuple[Job, ...]:
        """Return failed jobs that exhausted all retries."""
        return tuple(self._dead_letters)

    async def on_application_bootstrap(self) -> None:
        self._stopped = False
        self._discover_processors()
        loop = asyncio.get_running_loop()
        for queue_name in self._handlers:
            worker_count = self._concurrency.get(queue_name, 1)
            for _ in range(worker_count):
                self._workers.append(loop.create_task(self._worker_loop(queue_name)))

    async def on_application_shutdown(self) -> None:
        self._stopped = True
        for t in list(self._delayed_tasks):
            t.cancel()
        for w in self._workers:
            w.cancel()
        all_tasks = [*self._workers, *self._delayed_tasks]
        if all_tasks:
            await asyncio.gather(*all_tasks, return_exceptions=True)
        self._workers.clear()
        self._delayed_tasks.clear()

    def _discover_processors(self) -> None:
        ctx = get_default_app_container()
        if ctx is None:
            return
        container, _root = ctx
        scanned: set[int] = set()
        for inst in list(container._singletons.values()):
            if inst is None or inst is self or id(inst) in scanned:
                continue
            scanned.add(id(inst))
            cls = type(inst)
            proc_meta: ProcessorMetadata | None = getattr(cls, PROCESSOR_METADATA_KEY, None)
            if proc_meta is None:
                continue
            self._concurrency[proc_meta.queue_name] = proc_meta.concurrency
            q_handlers = self._handlers.setdefault(proc_meta.queue_name, {})
            for attr_name in dir(cls):
                if attr_name.startswith("__"):
                    continue
                raw_attr = getattr(cls, attr_name, None)
                h_meta: ProcessHandlerMetadata | None = getattr(
                    raw_attr, PROCESS_METADATA_KEY, None
                )
                if h_meta is None or not callable(raw_attr):
                    continue
                sig = inspect.signature(raw_attr)
                non_self = [p for n, p in sig.parameters.items() if n != "self"]
                accepts_job = bool(
                    non_self
                    and (
                        non_self[0].name == "job"
                        or non_self[0].annotation is Job
                        or non_self[0].annotation == "Job"
                    )
                )
                q_handlers[h_meta.job_name] = _BoundJobHandler(
                    callback=getattr(inst, attr_name),
                    meta=h_meta,
                    accepts_job=accepts_job,
                )

    async def enqueue(
        self,
        queue_name: str,
        job_name: str,
        payload: Any = None,
        *,
        delay: float = 0.0,
        max_retries: int | None = None,
    ) -> Job:
        """Enqueue a background job onto `queue_name` (optionally delayed by `delay` seconds)."""
        handler = self._resolve_handler(queue_name, job_name)
        retries = (
            max_retries if max_retries is not None else (handler.meta.max_retries if handler else 3)
        )
        job = Job(
            id=uuid.uuid4().hex,
            queue=queue_name,
            name=job_name,
            payload=payload,
            max_retries=retries,
        )
        if delay > 0:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._push_delayed(job, delay))
            self._delayed_tasks.add(task)
            task.add_done_callback(self._delayed_tasks.discard)
        else:
            await self._backend.push(job)
        return job

    async def drain(self, queue_name: str | None = None, *, timeout: float = 5.0) -> None:
        """Wait until all currently queued jobs finish processing (useful in tests)."""
        targets = [queue_name] if queue_name else list(self._handlers.keys())
        async with asyncio.timeout(timeout):
            for q in targets:
                await self._backend.join(q)

    async def _push_delayed(self, job: Job, delay: float) -> None:
        await asyncio.sleep(delay)
        if not self._stopped:
            await self._backend.push(job)

    def _resolve_handler(self, queue_name: str, job_name: str) -> _BoundJobHandler | None:
        q_map = self._handlers.get(queue_name)
        if not q_map:
            return None
        return q_map.get(job_name) or q_map.get("*")

    async def _worker_loop(self, queue_name: str) -> None:
        while not self._stopped:
            job = await self._backend.pop(queue_name)
            try:
                await self._execute_job(job)
            finally:
                self._backend.task_done(queue_name)

    async def _execute_job(self, job: Job) -> None:
        handler = self._resolve_handler(job.queue, job.name)
        if handler is None:
            job.status = "dead_letter"
            job.error = f"No @Process handler for '{job.queue}:{job.name}'"
            self._dead_letters.append(job)
            return

        total_attempts = job.max_retries + 1
        for attempt in range(total_attempts):
            job.attempts = attempt + 1
            job.status = "running"
            token = RequestContext.init()
            try:
                arg = job if handler.accepts_job else job.payload
                raw = handler.callback(arg)
                job.result = await raw if inspect.isawaitable(raw) else raw
                job.status = "completed"
                job.error = None
                return
            except Exception as exc:
                job.error = str(exc)
                if attempt + 1 >= total_attempts:
                    job.status = "dead_letter"
                    self._dead_letters.append(job)
                    logger.warning(
                        "Job '%s' (%s:%s) exhausted %d attempts: %s",
                        job.id,
                        job.queue,
                        job.name,
                        total_attempts,
                        exc,
                    )
                    return
                delay = handler.meta.backoff * (2**attempt)
                if delay > 0:
                    await asyncio.sleep(delay)
            finally:
                RequestContext.reset(token)


class QueueModule:
    """Dynamic module providing `QueueService` and `@Processor` worker execution."""

    @classmethod
    def for_root(
        cls,
        *,
        backend: QueueBackend | None = None,
        is_global: bool = True,
    ) -> type[Any]:
        svc = QueueService(backend=backend)

        @Module(
            providers=[ValueProvider(provide=QueueService, use_value=svc)],
            exports=[QueueService],
        )
        class _QueueDynamicModule:
            pass

        _QueueDynamicModule.__name__ = "QueueDynamicModule"
        if is_global:
            Global()(_QueueDynamicModule)
        return _QueueDynamicModule

    @classmethod
    def for_root_async(
        cls,
        *,
        use_factory: Callable[..., QueueService | QueueBackend],
        imports: Sequence[Any] = (),
        inject: Sequence[Any] = (),
        is_global: bool = True,
    ) -> type[Any]:
        async def _factory(*deps: Any) -> QueueService:
            raw = use_factory(*deps)
            res = await raw if inspect.isawaitable(raw) else raw
            return res if isinstance(res, QueueService) else QueueService(backend=res)

        @Module(
            imports=imports,
            providers=[
                FactoryProvider(
                    provide=QueueService,
                    use_factory=_factory,
                    inject=inject,
                )
            ],
            exports=[QueueService],
        )
        class _QueueAsyncDynamicModule:
            pass

        _QueueAsyncDynamicModule.__name__ = "QueueAsyncDynamicModule"
        if is_global:
            Global()(_QueueAsyncDynamicModule)
        return _QueueAsyncDynamicModule
