from __future__ import annotations

import math
import time
from abc import ABC
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from nestapi_framework.common.exceptions import NotFoundException
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.database.filtering import PrismaFilterSet
from nestapi_framework.database.pagination import (
    CursorPageQuery,
    OffsetPageQuery,
    PaginatedResponse,
)
from nestapi_framework.database.prisma.proxy import PrismaClientProxy
from nestapi_framework.database.prisma.service import PrismaService

TModel = TypeVar("TModel")
TCreateDTO = TypeVar("TCreateDTO", bound=BaseModel)
TUpdateDTO = TypeVar("TUpdateDTO", bound=BaseModel)


def _to_prisma_data(
    dto: BaseModel | dict[str, Any], *, exclude_none: bool = False
) -> dict[str, Any]:
    if isinstance(dto, BaseModel):
        return dto.model_dump(exclude_none=exclude_none)
    return dict(dto)


class BaseRepository(ABC, Generic[TModel, TCreateDTO, TUpdateDTO]):
    """Generic OOP repository wrapping a Prisma model delegate with soft-delete,
    multi-tenancy, declarative filtering, and keyset/offset pagination.
    """

    soft_delete: bool = False
    deleted_at_field: str = "deleted_at"
    tenant_field: str | None = None

    def __init__(
        self,
        prisma: PrismaService,
        model_name: str,
        *,
        soft_delete: bool | None = None,
        deleted_at_field: str | None = None,
        tenant_field: str | None = None,
    ) -> None:
        self._prisma = prisma
        self._model_name = model_name
        if soft_delete is not None:
            self.soft_delete = soft_delete
        if deleted_at_field is not None:
            self.deleted_at_field = deleted_at_field
        if tenant_field is not None:
            self.tenant_field = tenant_field

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def _delegate(self) -> Any:
        return getattr(self._prisma.active_client, self._model_name)

    def _scope_where(
        self,
        where: dict[str, Any] | None,
        *,
        with_deleted: bool = False,
    ) -> dict[str, Any] | None:
        scoped: dict[str, Any] = dict(where) if where else {}
        if self.soft_delete and not with_deleted and self.deleted_at_field not in scoped:
            scoped[self.deleted_at_field] = None
        if self.tenant_field is not None:
            tenant_id = RequestContext.get_tenant_id()
            if tenant_id is not None and self.tenant_field not in scoped:
                scoped[self.tenant_field] = tenant_id
        return scoped if (scoped or where is not None) else None

    def _scope_create_data(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        if self.soft_delete and self.deleted_at_field not in payload:
            payload[self.deleted_at_field] = None
        if self.tenant_field is not None:
            tenant_id = RequestContext.get_tenant_id()
            if tenant_id is not None and self.tenant_field not in payload:
                payload[self.tenant_field] = tenant_id
        return payload

    async def _timed(self, operation: str, coro: Any) -> Any:
        # PrismaClientProxy already records timings; only record fallback if custom/raw mock
        if isinstance(self._prisma.active_client, PrismaClientProxy):
            return await coro
        start = time.perf_counter()
        result = await coro
        elapsed_ms = (time.perf_counter() - start) * 1000
        self._prisma.record_query(
            f"{self._model_name}.{operation}",
            elapsed_ms,
            model=self._model_name,
            operation=operation,
        )
        return result

    async def find_by_id(
        self,
        id_value: Any,
        *,
        id_field: str = "id",
        include: dict[str, Any] | None = None,
        select: dict[str, Any] | None = None,
        with_deleted: bool = False,
    ) -> TModel | None:
        """Find a single record by its unique identifier."""
        needs_extra_filter = (self.soft_delete and not with_deleted) or (
            self.tenant_field is not None and RequestContext.get_tenant_id() is not None
        )
        if needs_extra_filter and hasattr(self._delegate, "find_first"):
            return await self.find_first(
                where={id_field: id_value},
                include=include,
                select=select,
                with_deleted=with_deleted,
            )

        kwargs: dict[str, Any] = {"where": {id_field: id_value}}
        if include is not None:
            kwargs["include"] = include
        if select is not None:
            kwargs["select"] = select
        result: TModel | None = await self._timed(
            "find_unique", self._delegate.find_unique(**kwargs)
        )
        if result is not None and needs_extra_filter and isinstance(result, dict):
            if (
                self.soft_delete
                and not with_deleted
                and result.get(self.deleted_at_field) is not None
            ):
                return None
            if self.tenant_field is not None:
                tid = RequestContext.get_tenant_id()
                if tid is not None and result.get(self.tenant_field) != tid:
                    return None
        return result

    async def find_one_or_fail(
        self,
        id_value: Any,
        *,
        id_field: str = "id",
        include: dict[str, Any] | None = None,
        select: dict[str, Any] | None = None,
    ) -> TModel:
        """Find a record by ID or raise `NotFoundException` (404)."""
        found = await self.find_by_id(id_value, id_field=id_field, include=include, select=select)
        if found is None:
            raise NotFoundException(f"{self._model_name.capitalize()} '{id_value}' not found")
        return found

    async def find_first(
        self,
        *,
        where: dict[str, Any] | None = None,
        order: dict[str, Any] | list[dict[str, Any]] | None = None,
        include: dict[str, Any] | None = None,
        select: dict[str, Any] | None = None,
        with_deleted: bool = False,
    ) -> TModel | None:
        """Find the first record matching `where`."""
        scoped_where = self._scope_where(where, with_deleted=with_deleted)
        if hasattr(self._delegate, "find_first"):
            kwargs: dict[str, Any] = {}
            if scoped_where is not None:
                kwargs["where"] = scoped_where
            if order is not None:
                kwargs["order"] = order
            if include is not None:
                kwargs["include"] = include
            if select is not None:
                kwargs["select"] = select
            res: TModel | None = await self._timed(
                "find_first", self._delegate.find_first(**kwargs)
            )
            return res
        rows = await self.find_many(
            where=where,
            order=order,
            take=1,
            include=include,
            select=select,
            with_deleted=with_deleted,
        )
        return rows[0] if rows else None

    async def find_many(
        self,
        *,
        where: dict[str, Any] | None = None,
        order: dict[str, Any] | list[dict[str, Any]] | None = None,
        take: int | None = None,
        skip: int | None = None,
        cursor: dict[str, Any] | None = None,
        include: dict[str, Any] | None = None,
        select: dict[str, Any] | None = None,
        with_deleted: bool = False,
    ) -> list[TModel]:
        """Find multiple records matching optional filter, ordering, and cursor options."""
        scoped_where = self._scope_where(where, with_deleted=with_deleted)
        kwargs: dict[str, Any] = {}
        if scoped_where is not None:
            kwargs["where"] = scoped_where
        if order is not None:
            kwargs["order"] = order
        if take is not None:
            kwargs["take"] = take
        if skip is not None:
            kwargs["skip"] = skip
        if cursor is not None:
            kwargs["cursor"] = cursor
        if include is not None:
            kwargs["include"] = include
        if select is not None:
            kwargs["select"] = select
        result: list[TModel] = await self._timed("find_many", self._delegate.find_many(**kwargs))
        return result

    async def find_with_deleted(
        self,
        *,
        where: dict[str, Any] | None = None,
        order: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> list[TModel]:
        """Find records including soft-deleted rows."""
        return await self.find_many(where=where, order=order, with_deleted=True)

    async def create(
        self,
        data: TCreateDTO | dict[str, Any],
        *,
        include: dict[str, Any] | None = None,
    ) -> TModel:
        """Create a new record (automatically applying `tenant_field` if active)."""
        payload = self._scope_create_data(_to_prisma_data(data))
        kwargs: dict[str, Any] = {"data": payload}
        if include is not None:
            kwargs["include"] = include
        result: TModel = await self._timed("create", self._delegate.create(**kwargs))
        return result

    async def create_many(
        self,
        items: list[TCreateDTO | dict[str, Any]],
        *,
        skip_duplicates: bool = False,
    ) -> int:
        """Bulk-insert multiple records in a single query."""
        payloads = [self._scope_create_data(_to_prisma_data(item)) for item in items]
        count_created: int = await self._timed(
            "create_many",
            self._delegate.create_many(data=payloads, skip_duplicates=skip_duplicates),
        )
        return count_created

    async def update(
        self,
        id_value: Any,
        data: TUpdateDTO | dict[str, Any],
        *,
        id_field: str = "id",
        include: dict[str, Any] | None = None,
    ) -> TModel:
        """Update an existing record by its unique identifier."""
        kwargs: dict[str, Any] = {
            "where": {id_field: id_value},
            "data": _to_prisma_data(data, exclude_none=True),
        }
        if include is not None:
            kwargs["include"] = include
        result: TModel = await self._timed("update", self._delegate.update(**kwargs))
        return result

    async def update_many(
        self,
        *,
        where: dict[str, Any] | None = None,
        data: TUpdateDTO | dict[str, Any],
    ) -> int:
        """Update all records matching `where`."""
        scoped_where = self._scope_where(where)
        kwargs: dict[str, Any] = {"data": _to_prisma_data(data, exclude_none=True)}
        if scoped_where is not None:
            kwargs["where"] = scoped_where
        updated_count: int = await self._timed("update_many", self._delegate.update_many(**kwargs))
        return updated_count

    async def upsert(
        self,
        *,
        where: dict[str, Any],
        create: TCreateDTO | dict[str, Any],
        update: TUpdateDTO | dict[str, Any],
        include: dict[str, Any] | None = None,
    ) -> TModel:
        """Atomically update an existing record or create a new one."""
        kwargs: dict[str, Any] = {
            "where": where,
            "data": {
                "create": self._scope_create_data(_to_prisma_data(create)),
                "update": _to_prisma_data(update, exclude_none=True),
            },
        }
        if include is not None:
            kwargs["include"] = include
        res: TModel = await self._timed("upsert", self._delegate.upsert(**kwargs))
        return res

    async def delete(
        self,
        id_value: Any,
        *,
        id_field: str = "id",
    ) -> TModel:
        """Delete a record (soft-deletes when `self.soft_delete` is `True`)."""
        if self.soft_delete:
            soft_res: TModel = await self._timed(
                "update",
                self._delegate.update(
                    where={id_field: id_value},
                    data={self.deleted_at_field: datetime.now(UTC)},
                ),
            )
            return soft_res
        result: TModel = await self._timed(
            "delete", self._delegate.delete(where={id_field: id_value})
        )
        return result

    async def restore(
        self,
        id_value: Any,
        *,
        id_field: str = "id",
    ) -> TModel:
        """Restore a soft-deleted record by clearing `deleted_at`."""
        restored: TModel = await self._timed(
            "update",
            self._delegate.update(
                where={id_field: id_value},
                data={self.deleted_at_field: None},
            ),
        )
        return restored

    async def force_delete(
        self,
        id_value: Any,
        *,
        id_field: str = "id",
    ) -> TModel:
        """Permanently delete a record from the database regardless of `soft_delete`."""
        result: TModel = await self._timed(
            "delete", self._delegate.delete(where={id_field: id_value})
        )
        return result

    async def delete_many(self, *, where: dict[str, Any] | None = None) -> int:
        """Delete all records matching `where` (soft-deletes when `soft_delete=True`)."""
        scoped_where = self._scope_where(where)
        if self.soft_delete:
            kwargs: dict[str, Any] = {"data": {self.deleted_at_field: datetime.now(UTC)}}
            if scoped_where is not None:
                kwargs["where"] = scoped_where
            cnt: int = await self._timed("update_many", self._delegate.update_many(**kwargs))
            return cnt
        del_kwargs: dict[str, Any] = {}
        if scoped_where is not None:
            del_kwargs["where"] = scoped_where
        del_cnt: int = await self._timed("delete_many", self._delegate.delete_many(**del_kwargs))
        return del_cnt

    async def count(
        self,
        where: dict[str, Any] | None = None,
        *,
        with_deleted: bool = False,
    ) -> int:
        """Return the number of records matching `where`."""
        scoped_where = self._scope_where(where, with_deleted=with_deleted)
        kwargs: dict[str, Any] = {}
        if scoped_where is not None:
            kwargs["where"] = scoped_where
        total: int = await self._timed("count", self._delegate.count(**kwargs))
        return total

    async def exists(self, where: dict[str, Any]) -> bool:
        """Return True if at least one active record matches `where`."""
        return (await self.count(where)) > 0

    async def paginate(
        self,
        page_query: CursorPageQuery | OffsetPageQuery | None = None,
        *,
        filters: PrismaFilterSet | None = None,
        where: dict[str, Any] | None = None,
        order: dict[str, Any] | list[dict[str, Any]] | None = None,
        cursor_field: str = "id",
        include: dict[str, Any] | None = None,
        include_total: bool = True,
    ) -> PaginatedResponse[TModel]:
        """Execute a filtered, sorted, cursor- or offset-paginated query in one call."""
        merged_where: dict[str, Any] | None = dict(where) if where else None
        effective_order = order

        if filters is not None:
            f_where, f_order = filters.to_prisma_query()
            if f_where:
                merged_where = {"AND": [merged_where, f_where]} if merged_where else f_where
            if f_order is not None and effective_order is None:
                effective_order = list(f_order)

        query = page_query or OffsetPageQuery()

        if isinstance(query, OffsetPageQuery):
            items = await self.find_many(
                where=merged_where,
                order=effective_order,
                skip=query.skip,
                take=query.per_page,
                include=include,
            )
            total = await self.count(merged_where) if include_total else None
            total_pages = max(1, math.ceil(total / query.per_page)) if total is not None else None
            has_more = (
                (query.skip + len(items) < total)
                if total is not None
                else (len(items) == query.per_page)
            )
            return PaginatedResponse[TModel](
                items=items,
                has_more=has_more,
                total_count=total,
                page=query.page,
                per_page=query.per_page,
                total_pages=total_pages,
            )

        # CursorPageQuery (`O(1)` keyset pagination fetching `limit + 1` to detect `has_more`)
        cursor_dict = {cursor_field: query.cursor} if query.cursor is not None else None
        cursor_skip = 1 if cursor_dict is not None else None
        raw_items = await self.find_many(
            where=merged_where,
            order=effective_order or {cursor_field: "asc"},
            take=query.limit + 1,
            skip=cursor_skip,
            cursor=cursor_dict,
            include=include,
        )
        has_more = len(raw_items) > query.limit
        page_items = raw_items[: query.limit]
        next_cursor: str | int | None = None
        if has_more and page_items:
            last = page_items[-1]
            next_cursor = (
                last.get(cursor_field)
                if isinstance(last, dict)
                else getattr(last, cursor_field, None)
            )
        total = await self.count(merged_where) if include_total else None
        return PaginatedResponse[TModel](
            items=page_items,
            next_cursor=next_cursor,
            has_more=has_more,
            total_count=total,
        )
