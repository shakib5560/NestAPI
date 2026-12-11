from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import Field

from nestapi_framework.typing.dto import BaseDTO, RequestDTO

T = TypeVar("T")


class CursorPageQuery(BaseDTO):
    """Cursor-based pagination query parameters (`O(1)` keyset pagination)."""

    cursor: str | int | None = None
    limit: int = Field(default=20, ge=1, le=100)


class OffsetPageQuery(RequestDTO):
    """Page/offset-based pagination query parameters (`?page=1&per_page=20`)."""

    page: int = Field(default=1, ge=1)
    per_page: int = Field(default=20, ge=1, le=100)

    @property
    def skip(self) -> int:
        return (self.page - 1) * self.per_page


class PaginatedResponse(BaseDTO, Generic[T]):
    """Generic cursor- or offset-paginated response envelope."""

    items: list[T]
    next_cursor: str | int | None = None
    has_more: bool = False
    total_count: int | None = None
    page: int | None = None
    per_page: int | None = None
    total_pages: int | None = None
