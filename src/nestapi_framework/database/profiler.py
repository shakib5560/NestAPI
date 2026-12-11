from __future__ import annotations

import logging
from typing import Any

from fastapi import Response

from nestapi_framework.common.exceptions import NPlusOneDetectedException
from nestapi_framework.common.interfaces import CallHandler, ExecutionContext, Interceptor
from nestapi_framework.concurrency.context import RequestContext

logger = logging.getLogger("nestapi_framework.database.profiler")


class QueryProfilerInterceptor(Interceptor):
    """Interceptor tracking per-request DB query count, duration, Server-Timing, and N+1 patterns.

    Emits `X-DB-Query-Count`, `X-DB-Query-Time-Ms`, and `Server-Timing` headers across ALL
    endpoint return types (DTOs, dicts, lists, and raw `Response` objects) via `RequestContext`.
    """

    def __init__(
        self,
        *,
        max_queries: int = 20,
        max_duplicates: int = 3,
        strict: bool = False,
    ) -> None:
        self._max_queries = max_queries
        self._max_duplicates = max_duplicates
        self._strict = strict

    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        result = await next_handler.handle()

        metrics = RequestContext.get_query_metrics()
        if metrics is None:
            return result

        total = metrics.total_count
        duration_ms = metrics.total_duration_ms
        duplicates = metrics.duplicate_counts(min_count=self._max_duplicates)

        count_str = str(total)
        dur_str = f"{duration_ms:.2f}"
        server_timing = f'db;dur={dur_str};desc="Prisma Queries ({count_str})"'

        RequestContext.set_response_header("X-DB-Query-Count", count_str)
        RequestContext.set_response_header("X-DB-Query-Time-Ms", dur_str)
        RequestContext.set_response_header("Server-Timing", server_timing)

        if isinstance(result, Response):
            result.headers["X-DB-Query-Count"] = count_str
            result.headers["X-DB-Query-Time-Ms"] = dur_str
            result.headers["Server-Timing"] = server_timing

        if context.request is not None:
            req = context.get_request()
            req.state.db_query_count = total
            req.state.db_query_time_ms = duration_ms

        if total > self._max_queries or duplicates:
            if self._strict:
                raise NPlusOneDetectedException(total_queries=total, duplicates=duplicates)
            method_str = context.request.method if context.request is not None else "TASK"
            path_str = context.request.url.path if context.request is not None else ""
            logger.warning(
                "Potential N+1 / excessive DB queries on %s %s: "
                "total=%d (limit=%d), duration=%.2fms, duplicates=%s",
                method_str,
                path_str,
                total,
                self._max_queries,
                duration_ms,
                duplicates,
            )

        return result
