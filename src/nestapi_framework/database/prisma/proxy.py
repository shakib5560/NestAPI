from __future__ import annotations

import copy
import inspect
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from nestapi_framework.concurrency.context import RequestContext

if TYPE_CHECKING:
    from nestapi_framework.database.prisma.service import PrismaService

_PROFILED_DELEGATE_OPS: frozenset[str] = frozenset(
    {
        "find_unique",
        "find_first",
        "find_many",
        "create",
        "create_many",
        "update",
        "update_many",
        "upsert",
        "delete",
        "delete_many",
        "count",
        "group_by",
    }
)

_PROFILED_CLIENT_OPS: frozenset[str] = frozenset(
    {
        "execute_raw",
        "query_raw",
        "query_first",
    }
)

_SAVEPOINT_CREATE_RE = re.compile(r"^\s*SAVEPOINT\s+([A-Za-z0-9_]+)\s*;?\s*$", re.IGNORECASE)
_SAVEPOINT_ROLLBACK_RE = re.compile(
    r"^\s*ROLLBACK\s+TO\s+(?:SAVEPOINT\s+)?([A-Za-z0-9_]+)\s*;?\s*$", re.IGNORECASE
)
_SAVEPOINT_RELEASE_RE = re.compile(
    r"^\s*RELEASE\s+(?:SAVEPOINT\s+)?([A-Za-z0-9_]+)\s*;?\s*$", re.IGNORECASE
)


class PrismaDelegateProxy:
    """Zero-allocation model delegate proxy adding universal query profiling and tx lock safety."""

    __slots__ = ("_delegate", "_model_name", "_service")

    def __init__(self, delegate: Any, model_name: str, service: PrismaService) -> None:
        self._delegate = delegate
        self._model_name = model_name
        self._service = service

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._delegate, name)
        if name not in _PROFILED_DELEGATE_OPS or not callable(attr):
            return attr

        model_name = self._model_name
        service = self._service

        async def _instrumented_call(*args: Any, **kwargs: Any) -> Any:
            tx_lock = RequestContext.get_transaction_lock()
            start = time.perf_counter()
            if tx_lock is not None:
                async with tx_lock:
                    raw = attr(*args, **kwargs)
                    res = await raw if inspect.isawaitable(raw) else raw
            else:
                raw = attr(*args, **kwargs)
                res = await raw if inspect.isawaitable(raw) else raw
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            service.record_query(
                f"{model_name}.{name}",
                elapsed_ms,
                model=model_name,
                operation=name,
            )
            return res

        return _instrumented_call


class PrismaClientProxy:
    """Transparent proxy around a Prisma client or transaction client."""

    __slots__ = ("_client", "_delegate_cache", "_service")

    def __init__(self, client: Any, service: PrismaService) -> None:
        self._client = client
        self._service = service
        self._delegate_cache: dict[str, PrismaDelegateProxy] = {}

    @property
    def raw_client(self) -> Any:
        """Return the unwrapped Prisma client or transaction object."""
        return self._client

    def __getattr__(self, name: str) -> Any:
        if name in self._delegate_cache:
            return self._delegate_cache[name]

        attr = getattr(self._client, name)
        if name in _PROFILED_CLIENT_OPS and callable(attr):
            service = self._service

            async def _instrumented_raw(*args: Any, **kwargs: Any) -> Any:
                tx_lock = RequestContext.get_transaction_lock()
                start = time.perf_counter()
                if tx_lock is not None:
                    async with tx_lock:
                        raw = attr(*args, **kwargs)
                        res = await raw if inspect.isawaitable(raw) else raw
                else:
                    raw = attr(*args, **kwargs)
                    res = await raw if inspect.isawaitable(raw) else raw
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                sql_preview = str(args[0]) if args else name
                service.record_query(sql_preview, elapsed_ms, model="$raw", operation=name)
                return res

            return _instrumented_raw

        if callable(attr) or name.startswith("_"):
            return attr

        proxy = PrismaDelegateProxy(attr, name, self._service)
        self._delegate_cache[name] = proxy
        return proxy


# ---------------------------------------------------------------------------
# In-Memory Prisma-Compatible Dev Fallback Engine (`dev_fallback=True`)
# ---------------------------------------------------------------------------


def _matches_where(record: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True

    for key, condition in where.items():
        if key == "AND":
            clauses = condition if isinstance(condition, list) else [condition]
            if not all(_matches_where(record, c) for c in clauses):
                return False
            continue
        if key == "OR":
            clauses = condition if isinstance(condition, list) else [condition]
            if not any(_matches_where(record, c) for c in clauses):
                return False
            continue
        if key == "NOT":
            clauses = condition if isinstance(condition, list) else [condition]
            if any(_matches_where(record, c) for c in clauses):
                return False
            continue

        val = record.get(key)
        if isinstance(condition, dict):
            if not _matches_field_ops(val, condition):
                return False
        else:
            if val != condition:
                return False
    return True


def _matches_field_ops(val: Any, ops: dict[str, Any]) -> bool:
    insensitive = str(ops.get("mode", "")).lower() == "insensitive"
    for op, target in ops.items():
        if op == "mode":
            continue
        if op == "equals":
            if insensitive and isinstance(val, str) and isinstance(target, str):
                if val.lower() != target.lower():
                    return False
            elif val != target:
                return False
        elif op == "not":
            if val == target:
                return False
        elif op == "in":
            if val not in target:
                return False
        elif op == "notIn":
            if val in target:
                return False
        elif op == "lt":
            if val is None or not (val < target):
                return False
        elif op == "lte":
            if val is None or not (val <= target):
                return False
        elif op == "gt":
            if val is None or not (val > target):
                return False
        elif op == "gte":
            if val is None or not (val >= target):
                return False
        elif op == "contains":
            if not isinstance(val, str) or not isinstance(target, str):
                return False
            hay = val.lower() if insensitive else val
            needle = target.lower() if insensitive else target
            if needle not in hay:
                return False
        elif op == "startsWith":
            if not isinstance(val, str) or not isinstance(target, str):
                return False
            hay = val.lower() if insensitive else val
            needle = target.lower() if insensitive else target
            if not hay.startswith(needle):
                return False
        elif op == "endsWith":
            if not isinstance(val, str) or not isinstance(target, str):
                return False
            hay = val.lower() if insensitive else val
            needle = target.lower() if insensitive else target
            if not hay.endswith(needle):
                return False
    return True


def _apply_ordering(
    items: list[dict[str, Any]],
    order: dict[str, Any] | list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if not order:
        return items
    specs = order if isinstance(order, list) else [order]
    result = list(items)
    for spec in reversed(specs):
        for field_name, direction in reversed(list(spec.items())):
            reverse = str(direction).lower() == "desc"

            def _sort_key(rec: dict[str, Any], f: str = field_name) -> tuple[bool, Any]:
                return (rec.get(f) is None, rec.get(f))

            result.sort(key=_sort_key, reverse=reverse)
    return result


def _project_fields(record: dict[str, Any], select: dict[str, Any] | None) -> dict[str, Any]:
    if not select:
        return dict(record)
    return {k: v for k, v in record.items() if select.get(k)}


class _InMemoryModelDelegate:
    """Prisma-compatible async model delegate backed by an in-memory table store."""

    def __init__(
        self,
        tables: dict[str, dict[Any, dict[str, Any]]],
        counters: dict[str, int],
        model_name: str,
    ) -> None:
        self._tables = tables
        self._counters = counters
        self._model_name = model_name

    @property
    def _store(self) -> dict[Any, dict[str, Any]]:
        return self._tables.setdefault(self._model_name, {})

    def _next_id(self) -> int:
        nxt = self._counters.get(self._model_name, 0) + 1
        while nxt in self._store:
            nxt += 1
        self._counters[self._model_name] = nxt
        return nxt

    async def find_unique(
        self,
        *,
        where: dict[str, Any],
        include: dict[str, Any] | None = None,  # noqa: ARG002
        select: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if len(where) == 1 and "id" in where:
            rec = self._store.get(where["id"])
            if rec is None:
                return None
            return _project_fields(rec, select)
        for rec in self._store.values():
            if _matches_where(rec, where):
                return _project_fields(rec, select)
        return None

    async def find_first(
        self,
        *,
        where: dict[str, Any] | None = None,
        order: dict[str, Any] | list[dict[str, Any]] | None = None,
        skip: int | None = None,
        include: dict[str, Any] | None = None,  # noqa: ARG002
        select: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        rows = await self.find_many(where=where, order=order, skip=skip, take=1, select=select)
        return rows[0] if rows else None

    async def find_many(
        self,
        *,
        where: dict[str, Any] | None = None,
        order: dict[str, Any] | list[dict[str, Any]] | None = None,
        take: int | None = None,
        skip: int | None = None,
        cursor: dict[str, Any] | None = None,
        include: dict[str, Any] | None = None,  # noqa: ARG002
        select: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        matched = [dict(r) for r in self._store.values() if _matches_where(r, where)]
        ordered = _apply_ordering(matched, order)

        if cursor:
            c_field, c_val = next(iter(cursor.items()))
            for idx, r in enumerate(ordered):
                if r.get(c_field) == c_val:
                    ordered = ordered[idx:]
                    break

        if skip:
            ordered = ordered[skip:]
        if take is not None:
            ordered = ordered[:take]

        return [_project_fields(r, select) for r in ordered]

    async def create(
        self,
        *,
        data: dict[str, Any],
        include: dict[str, Any] | None = None,  # noqa: ARG002
        select: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        rec = dict(data)
        if "id" not in rec or rec["id"] is None:
            rec["id"] = self._next_id()
        rec.setdefault("created_at", now)
        rec.setdefault("updated_at", now)
        self._store[rec["id"]] = rec
        return _project_fields(rec, select)

    async def create_many(
        self,
        *,
        data: list[dict[str, Any]],
        skip_duplicates: bool = False,  # noqa: ARG002
    ) -> int:
        for item in data:
            await self.create(data=item)
        return len(data)

    async def update(
        self,
        *,
        where: dict[str, Any],
        data: dict[str, Any],
        include: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> dict[str, Any]:
        existing = await self.find_unique(where=where)
        if existing is None:
            raise KeyError(f"{self._model_name} matching {where!r} not found")
        pk = existing["id"]
        updated = {**self._store[pk], **data, "updated_at": datetime.now(UTC)}
        self._store[pk] = updated
        return dict(updated)

    async def update_many(
        self,
        *,
        where: dict[str, Any] | None = None,
        data: dict[str, Any],
    ) -> int:
        count = 0
        now = datetime.now(UTC)
        for pk, rec in list(self._store.items()):
            if _matches_where(rec, where):
                self._store[pk] = {**rec, **data, "updated_at": now}
                count += 1
        return count

    async def upsert(
        self,
        *,
        where: dict[str, Any],
        data: dict[str, Any],
        include: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> dict[str, Any]:
        existing = await self.find_unique(where=where)
        if existing is not None:
            upd_payload = data.get("update", data)
            return await self.update(where={"id": existing["id"]}, data=upd_payload)
        create_payload = data.get("create", data)
        return await self.create(data=create_payload)

    async def delete(self, *, where: dict[str, Any]) -> dict[str, Any]:
        existing = await self.find_unique(where=where)
        if existing is None:
            raise KeyError(f"{self._model_name} matching {where!r} not found")
        return dict(self._store.pop(existing["id"]))

    async def delete_many(self, *, where: dict[str, Any] | None = None) -> int:
        count = 0
        for pk, rec in list(self._store.items()):
            if _matches_where(rec, where):
                del self._store[pk]
                count += 1
        return count

    async def count(self, *, where: dict[str, Any] | None = None) -> int:
        return sum(1 for r in self._store.values() if _matches_where(r, where))


class DevFallbackPrismaClient:
    """Zero-dependency in-memory Prisma client supporting CRUD, filters, `.tx()`, and SAVEPOINTs."""

    def __init__(
        self,
        *,
        _tables: dict[str, dict[Any, dict[str, Any]]] | None = None,
        _counters: dict[str, int] | None = None,
    ) -> None:
        self._tables: dict[str, dict[Any, dict[str, Any]]] = _tables if _tables is not None else {}
        self._counters: dict[str, int] = _counters if _counters is not None else {}
        self._delegates: dict[str, _InMemoryModelDelegate] = {}
        self._savepoints: dict[
            str, tuple[dict[str, dict[Any, dict[str, Any]]], dict[str, int]]
        ] = {}
        self.connected = False

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def execute_raw(self, query: str, *args: Any) -> int:  # noqa: ARG002
        m_create = _SAVEPOINT_CREATE_RE.match(query)
        if m_create:
            sp_name = m_create.group(1)
            self._savepoints[sp_name] = (
                copy.deepcopy(self._tables),
                dict(self._counters),
            )
            return 0

        m_rb = _SAVEPOINT_ROLLBACK_RE.match(query)
        if m_rb:
            sp_name = m_rb.group(1)
            if sp_name in self._savepoints:
                snap_tables, snap_counters = self._savepoints[sp_name]
                self._tables.clear()
                self._tables.update(copy.deepcopy(snap_tables))
                self._counters.clear()
                self._counters.update(snap_counters)
            return 0

        m_rel = _SAVEPOINT_RELEASE_RE.match(query)
        if m_rel:
            self._savepoints.pop(m_rel.group(1), None)
            return 0

        return 0

    async def query_raw(self, query: str, *args: Any) -> list[dict[str, Any]]:  # noqa: ARG002
        if query.strip().upper().startswith("SELECT 1"):
            return [{"1": 1}]
        return []

    @asynccontextmanager
    async def tx(self, **_kwargs: Any) -> AsyncIterator[DevFallbackPrismaClient]:
        snap_tables = copy.deepcopy(self._tables)
        snap_counters = dict(self._counters)
        tx_client = DevFallbackPrismaClient(
            _tables=self._tables,
            _counters=self._counters,
        )
        tx_client.connected = self.connected
        try:
            yield tx_client
        except Exception:
            self._tables.clear()
            self._tables.update(snap_tables)
            self._counters.clear()
            self._counters.update(snap_counters)
            raise

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        delegate = self._delegates.get(name)
        if delegate is None:
            delegate = _InMemoryModelDelegate(self._tables, self._counters, name)
            self._delegates[name] = delegate
        return delegate
