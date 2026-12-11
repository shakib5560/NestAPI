from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from nestapi_framework.common.exceptions import BadRequestException

_META_KEY = "x_nestapi_filter"

_OP_MAP: dict[str, str] = {
    "eq": "equals",
    "equals": "equals",
    "ne": "not",
    "not": "not",
    "gt": "gt",
    "gte": "gte",
    "lt": "lt",
    "lte": "lte",
    "in": "in",
    "not_in": "notIn",
    "contains": "contains",
    "startswith": "startsWith",
    "starts_with": "startsWith",
    "startsWith": "startsWith",
    "endswith": "endsWith",
    "ends_with": "endsWith",
    "endsWith": "endsWith",
}


def FilterField(
    default: Any = None,
    *,
    field: str | None = None,
    op: str = "eq",
    mode: str | None = None,
    description: str | None = None,
) -> Any:
    """Declare a declarative Prisma `where` filter field on a `PrismaFilterSet`."""
    if op not in _OP_MAP:
        raise ValueError(f"Unsupported FilterField op '{op}'. Allowed: {sorted(_OP_MAP)}")
    return Field(
        default=default,
        description=description,
        json_schema_extra={
            _META_KEY: {
                "kind": "filter",
                "field": field,
                "op": _OP_MAP[op],
                "mode": mode,
            }
        },
    )


def SearchField(
    *,
    fields: Sequence[str],
    default: str | None = None,
    insensitive: bool = True,
    description: str | None = "Case-insensitive text search",
) -> Any:
    """Declare a multi-column `OR` text search field on a `PrismaFilterSet`."""
    if not fields:
        raise ValueError("SearchField requires at least one target column name.")
    return Field(
        default=default,
        description=description,
        json_schema_extra={
            _META_KEY: {
                "kind": "search",
                "fields": list(fields),
                "insensitive": insensitive,
            }
        },
    )


def SortField(
    *,
    allowed: Sequence[str],
    default: str | None = None,
    description: str | None = "Comma-separated sort fields (prefix '-' for DESC)",
) -> Any:
    """Declare a safe allow-listed ordering field (e.g. `sort='-created_at,price'`)."""
    if not allowed:
        raise ValueError("SortField requires a non-empty `allowed` fields sequence.")
    return Field(
        default=default,
        description=description,
        json_schema_extra={
            _META_KEY: {
                "kind": "sort",
                "allowed": list(allowed),
            }
        },
    )


class PrismaFilterSet(BaseModel):
    """Declarative query filter, search, and sort builder compiling to Prisma AST dicts.

    Can be used directly in FastAPI controllers via `filters: MyFilter = Depends()`.
    """

    model_config = ConfigDict(
        extra="ignore",
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    def to_prisma_query(self) -> tuple[dict[str, Any], list[dict[str, str]] | None]:
        """Compile populated fields into `(where_dict, order_list)` in `O(F)` fields."""
        where: dict[str, Any] = {}
        and_clauses: list[dict[str, Any]] = []
        order_list: list[dict[str, str]] = []

        for attr_name, field_info in type(self).model_fields.items():
            val = getattr(self, attr_name)
            if val is None or val == "":
                continue

            extra = field_info.json_schema_extra
            spec: dict[str, Any] | None = (
                extra.get(_META_KEY) if isinstance(extra, dict) else None  # type: ignore[assignment]
            )
            if spec is None:
                where[attr_name] = val
                continue

            kind = spec.get("kind")
            if kind == "filter":
                col = spec.get("field") or attr_name
                prisma_op: str = spec["op"]
                mode: str | None = spec.get("mode")
                if prisma_op == "equals" and mode is None:
                    cond: Any = val
                else:
                    cond = {prisma_op: val}
                    if mode is not None:
                        cond["mode"] = mode

                if col in where:
                    if not isinstance(where[col], dict):
                        where[col] = {"equals": where[col]}
                    if isinstance(cond, dict):
                        where[col].update(cond)
                    else:
                        and_clauses.append({col: cond})
                else:
                    where[col] = cond

            elif kind == "search" and isinstance(val, str):
                target_cols: list[str] = spec["fields"]
                insensitive: bool = bool(spec.get("insensitive", True))
                or_items: list[dict[str, Any]] = []
                for col in target_cols:
                    clause: dict[str, Any] = {"contains": val}
                    if insensitive:
                        clause["mode"] = "insensitive"
                    or_items.append({col: clause})
                and_clauses.append({"OR": or_items})

            elif kind == "sort" and isinstance(val, str):
                allowed_set = set(spec["allowed"])
                for token in (t.strip() for t in val.split(",") if t.strip()):
                    direction = "desc" if token.startswith("-") else "asc"
                    col_name = token.lstrip("+-")
                    if col_name not in allowed_set:
                        raise BadRequestException(
                            f"Invalid sort field '{col_name}'. Allowed: {sorted(allowed_set)}"
                        )
                    order_list.append({col_name: direction})

        if and_clauses:
            if where:
                where = {"AND": [where, *and_clauses]}
            elif len(and_clauses) == 1:
                where = and_clauses[0]
            else:
                where = {"AND": and_clauses}

        return where, (order_list or None)
