from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.lifecycle import OnApplicationBootstrap, OnApplicationShutdown
from nestapi_framework.concurrency.context import RequestContext, get_default_app_container
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module

logger = logging.getLogger("nestapi_framework.schedule")

F = TypeVar("F", bound=Callable[..., Any])

SCHEDULE_METADATA_KEY = "__nestapi_schedule__"


def _parse_cron_field(expr: str, min_val: int, max_val: int) -> frozenset[int]:
    """Parse a single 5-field cron token (`*`, `*/n`, `a`, `a-b`, `a-b/n`, comma lists)."""
    values: set[int] = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = int(step_str)
            if step < 1:
                raise ValueError(f"Invalid cron step '{expr}'")
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            s_str, e_str = base.split("-", 1)
            start, end = int(s_str), int(e_str)
        else:
            start = end = int(base)

        if start < min_val or end > max_val or start > end:
            raise ValueError(f"Cron value out of range [{min_val}..{max_val}] in '{expr}'")
        values.update(range(start, end + 1, step))

    if not values:
        raise ValueError(f"Empty cron field '{expr}'")
    return frozenset(values)


class CronExpression:
    """Zero-dependency 5-field cron expression evaluator (`min hour dom month dow`)."""

    __slots__ = ("days", "dows", "expression", "hours", "minutes", "months")

    def __init__(self, expression: str) -> None:
        self.expression = expression.strip()
        parts = self.expression.split()
        if len(parts) != 5:
            raise ValueError(
                f"Invalid cron expression '{expression}': expected 5 fields (min hour dom mon dow)."
            )
        self.minutes = _parse_cron_field(parts[0], 0, 59)
        self.hours = _parse_cron_field(parts[1], 0, 23)
        self.days = _parse_cron_field(parts[2], 1, 31)
        self.months = _parse_cron_field(parts[3], 1, 12)
        raw_dows = _parse_cron_field(parts[4], 0, 7)
        # Normalize Sunday (0 or 7 -> 0)
        self.dows = frozenset(0 if d == 7 else d for d in raw_dows)

    def matches(self, dt: datetime) -> bool:
        """Return `True` if `dt` matches this cron schedule (cron dow: Sunday=0..Saturday=6)."""
        cron_dow = (dt.weekday() + 1) % 7
        return (
            dt.minute in self.minutes
            and dt.hour in self.hours
            and dt.day in self.days
            and dt.month in self.months
            and cron_dow in self.dows
        )

    def next_run(self, after: datetime | None = None) -> datetime:
        """Compute the next UTC `datetime` strictly after `after` matching this cron expression."""
        base = after or datetime.now(UTC)
        candidate = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit = candidate + timedelta(days=366 * 4)
        while candidate <= limit:
            if candidate.month not in self.months:
                next_month = candidate.month + 1
                year = candidate.year + (1 if next_month > 12 else 0)
                month = 1 if next_month > 12 else next_month
                candidate = candidate.replace(year=year, month=month, day=1, hour=0, minute=0)
                continue
            cron_dow = (candidate.weekday() + 1) % 7
            if candidate.day not in self.days or cron_dow not in self.dows:
                candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
                continue
            if candidate.hour not in self.hours:
                candidate = (candidate + timedelta(hours=1)).replace(minute=0)
                continue
            if candidate.minute in self.minutes:
                return candidate
            candidate += timedelta(minutes=1)
        raise ValueError(f"No matching run time found for cron expression '{self.expression}'")


@dataclass(frozen=True, slots=True)
class ScheduleMetadata:
    kind: str  # "cron" | "interval" | "timeout"
    name: str
    cron: str | None = None
    seconds: float | None = None


def _attach_schedule(func: F, meta: ScheduleMetadata) -> F:
    existing: tuple[ScheduleMetadata, ...] = getattr(func, SCHEDULE_METADATA_KEY, ())
    setattr(func, SCHEDULE_METADATA_KEY, (*existing, meta))
    return func


def Cron(expression: str, *, name: str | None = None) -> Callable[[F], F]:
    """Schedule an `@Injectable` method on a 5-field cron expression (e.g. `'*/5 * * * *'`)."""
    CronExpression(expression)  # validate eagerly at import time

    def decorator(func: F) -> F:
        return _attach_schedule(
            func,
            ScheduleMetadata(kind="cron", name=name or func.__qualname__, cron=expression),
        )

    return decorator


def Interval(seconds: float, *, name: str | None = None) -> Callable[[F], F]:
    """Schedule an `@Injectable` method to run repeatedly every `seconds`."""
    if seconds <= 0:
        raise ValueError("@Interval seconds must be > 0")

    def decorator(func: F) -> F:
        return _attach_schedule(
            func,
            ScheduleMetadata(kind="interval", name=name or func.__qualname__, seconds=seconds),
        )

    return decorator


def TimeoutTask(delay: float, *, name: str | None = None) -> Callable[[F], F]:
    """Schedule an `@Injectable` method to run once after `delay` seconds from bootstrap."""
    if delay < 0:
        raise ValueError("@TimeoutTask delay must be >= 0")

    def decorator(func: F) -> F:
        return _attach_schedule(
            func,
            ScheduleMetadata(kind="timeout", name=name or func.__qualname__, seconds=delay),
        )

    return decorator


@Injectable(scope=Scope.SINGLETON)
class SchedulerService(OnApplicationBootstrap, OnApplicationShutdown):
    """Lifecycle-managed async scheduler for `@Cron`, `@Interval`, and `@TimeoutTask` jobs."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._stopped = False

    @property
    def active_jobs(self) -> tuple[str, ...]:
        return tuple(self._tasks.keys())

    async def on_application_bootstrap(self) -> None:
        self._stopped = False
        ctx = get_default_app_container()
        if ctx is None:
            return
        container, _root_ref = ctx
        scanned: set[int] = set()
        for inst in list(container._singletons.values()):
            if inst is None or inst is self or id(inst) in scanned:
                continue
            scanned.add(id(inst))
            cls = type(inst)
            for attr_name in dir(cls):
                if attr_name.startswith("__"):
                    continue
                raw_attr = getattr(cls, attr_name, None)
                metas: tuple[ScheduleMetadata, ...] = getattr(raw_attr, SCHEDULE_METADATA_KEY, ())
                if not metas:
                    continue
                bound = getattr(inst, attr_name)
                for meta in metas:
                    self._start_job(meta, bound)

    async def on_application_shutdown(self) -> None:
        self._stopped = True
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

    def _start_job(self, meta: ScheduleMetadata, callback: Callable[[], Any]) -> None:
        loop = asyncio.get_running_loop()
        if meta.kind == "interval":
            assert meta.seconds is not None
            task = loop.create_task(self._run_interval(meta.name, meta.seconds, callback))
        elif meta.kind == "timeout":
            assert meta.seconds is not None
            task = loop.create_task(self._run_timeout(meta.name, meta.seconds, callback))
        else:
            assert meta.cron is not None
            expr = CronExpression(meta.cron)
            task = loop.create_task(self._run_cron(meta.name, expr, callback))
        self._tasks[meta.name] = task

    async def _invoke_in_context(self, name: str, callback: Callable[[], Any]) -> None:
        token = RequestContext.init()
        try:
            raw = callback()
            if inspect.isawaitable(raw):
                await raw
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduled job '%s' failed", name)
        finally:
            RequestContext.reset(token)

    async def _run_interval(self, name: str, seconds: float, callback: Callable[[], Any]) -> None:
        while not self._stopped:
            await asyncio.sleep(seconds)
            if self._stopped:
                break
            await self._invoke_in_context(name, callback)

    async def _run_timeout(self, name: str, delay: float, callback: Callable[[], Any]) -> None:
        if delay > 0:
            await asyncio.sleep(delay)
        if not self._stopped:
            await self._invoke_in_context(name, callback)

    async def _run_cron(self, name: str, expr: CronExpression, callback: Callable[[], Any]) -> None:
        while not self._stopped:
            now = datetime.now(UTC)
            nxt = expr.next_run(now)
            sleep_for = max(0.0, (nxt - now).total_seconds())
            await asyncio.sleep(sleep_for)
            if self._stopped:
                break
            await self._invoke_in_context(name, callback)


class ScheduleModule:
    """Dynamic module enabling `@Cron`, `@Interval`, and `@TimeoutTask` scheduling."""

    @classmethod
    def for_root(cls, *, is_global: bool = True) -> type[Any]:
        @Module(
            providers=[SchedulerService],
            exports=[SchedulerService],
        )
        class _ScheduleDynamicModule:
            pass

        _ScheduleDynamicModule.__name__ = "ScheduleDynamicModule"
        if is_global:
            Global()(_ScheduleDynamicModule)
        return _ScheduleDynamicModule
