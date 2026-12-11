from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from fastapi import Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

F = TypeVar("F", bound=Callable[..., Any])

SSE_METADATA_KEY = "__nestapi_sse__"


@dataclass(slots=True)
class SseEvent:
    """A single Server-Sent Event frame."""

    data: Any
    event: str | None = None
    id: str | None = None
    retry: int | None = None

    def encode(self) -> bytes:
        payload = self.data
        if isinstance(payload, BaseModel):
            text = payload.model_dump_json(by_alias=True)
        elif isinstance(payload, (dict, list, int, float, bool)) or payload is None:
            text = json.dumps(payload, default=str)
        else:
            text = str(payload)
        lines: list[str] = []
        if self.id is not None:
            lines.append(f"id: {self.id}")
        if self.event is not None:
            lines.append(f"event: {self.event}")
        if self.retry is not None:
            lines.append(f"retry: {self.retry}")
        for line in text.splitlines() or [""]:
            lines.append(f"data: {line}")
        return ("\n".join(lines) + "\n\n").encode("utf-8")


@dataclass(slots=True)
class SseRouteMetadata:
    path: str
    heartbeat: float | None
    summary: str | None = None
    description: str | None = None
    tags: tuple[str, ...] | None = None
    fastapi_kwargs: dict[str, Any] = field(default_factory=dict)

    def wrap_generator(self, result: Any, request: Request) -> StreamingResponse:
        return sse_response(result, request, heartbeat=self.heartbeat)


def sse_response(
    source: Any,
    request: Request | None = None,
    *,
    heartbeat: float | None = 15.0,
) -> StreamingResponse:
    """Wrap an async/sync iterator into a proxy-safe `text/event-stream` response."""

    async def _iterate() -> AsyncIterator[Any]:
        if hasattr(source, "__aiter__"):
            async for item in source:
                yield item
        else:
            for item in source:
                yield item

    async def _stream() -> AsyncIterator[bytes]:
        it = _iterate().__aiter__()
        pending: asyncio.Task[Any] | None = None
        try:
            while True:
                if request is not None and await request.is_disconnected():
                    break
                if pending is None:
                    pending = asyncio.ensure_future(it.__anext__())
                try:
                    if heartbeat:
                        item = await asyncio.wait_for(asyncio.shield(pending), heartbeat)
                    else:
                        item = await pending
                except TimeoutError:
                    yield b": keep-alive\n\n"
                    continue
                except StopAsyncIteration:
                    break
                pending = None
                frame = item if isinstance(item, SseEvent) else SseEvent(data=item)
                yield frame.encode()
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
            aclose = getattr(it, "aclose", None)
            if aclose is not None:
                with contextlib.suppress(Exception):
                    await aclose()

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def Sse(
    path: str = "",
    *,
    heartbeat: float | None = 15.0,
    summary: str | None = None,
    description: str | None = None,
    tags: Sequence[str] | None = None,
    **fastapi_kwargs: Any,
) -> Callable[[F], F]:
    """Register an async-generator controller method as a Server-Sent Events stream."""
    norm = "" if not path or path == "/" else "/" + path.lstrip("/")

    def decorator(func: F) -> F:
        setattr(
            func,
            SSE_METADATA_KEY,
            SseRouteMetadata(
                path=norm,
                heartbeat=heartbeat,
                summary=summary,
                description=description,
                tags=tuple(tags) if tags is not None else None,
                fastapi_kwargs=dict(fastapi_kwargs),
            ),
        )
        return func

    return decorator


def is_async_gen(fn: Any) -> bool:
    return inspect.isasyncgenfunction(fn)
