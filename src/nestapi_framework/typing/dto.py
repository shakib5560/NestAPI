from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, create_model
from pydantic.fields import FieldInfo


def to_camel(field_name: str) -> str:
    """Convert a `snake_case` field name into `camelCase` for JSON serialization."""
    parts = field_name.split("_")
    return parts[0] + "".join(word.capitalize() for word in parts[1:] if word)


class BaseDTO(BaseModel):
    """Strict Pydantic v2 DTO with camelCase JSON aliasing and no extra fields."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        alias_generator=to_camel,
    )


StrictDTO = BaseDTO


class ImmutableDTO(BaseDTO):
    """Frozen, immutable strict DTO for value objects and read models."""

    model_config = ConfigDict(
        frozen=True,
        strict=True,
        extra="forbid",
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        alias_generator=to_camel,
    )


class RequestDTO(BaseModel):
    """Ergonomic input DTO with camelCase aliasing, extra='forbid', and smart coercion
    for `UUID`, `datetime`, `date`, `Decimal`, and `Enum` values across JSON and Python dicts.
    """

    model_config = ConfigDict(
        strict=False,
        extra="forbid",
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        alias_generator=to_camel,
    )


class ResponseDTO(BaseModel):
    """Output DTO that safely ignores unexposed internal ORM columns (`extra='ignore'`)."""

    model_config = ConfigDict(
        strict=False,
        extra="ignore",
        from_attributes=True,
        populate_by_name=True,
        alias_generator=to_camel,
    )


def PartialDTO(
    base_cls: type[BaseModel],
    *,
    name: str | None = None,
) -> type[BaseModel]:
    """Generate a derived DTO where every field of `base_cls` is optional (`T | None = None`).

    Inspired by NestJS `PartialType(CreateDto)`. Preserves field constraints (`min_length`,
    `gt`, etc.) and `model_config`.
    """
    model_name = name or f"Partial{base_cls.__name__}"
    field_defs: dict[str, Any] = {}

    for f_name, f_info in base_cls.model_fields.items():
        ann = f_info.annotation if f_info.annotation is not None else Any
        optional_ann = ann | None
        new_field = FieldInfo(
            default=None,
            alias=f_info.alias,
            title=f_info.title,
            description=f_info.description,
            examples=f_info.examples,
        )
        # Preserve metadata constraints (e.g. MinLen, Gt, MaxLen from annotated_types)
        new_field.metadata = list(f_info.metadata)
        field_defs[f_name] = (optional_ann, new_field)

    cfg = ConfigDict(**dict(base_cls.model_config))  # type: ignore[typeddict-item]
    derived: type[BaseModel] = create_model(
        model_name,
        __config__=cfg,
        **field_defs,
    )
    return derived


def PickDTO(
    base_cls: type[BaseModel],
    fields: Sequence[str],
    *,
    name: str | None = None,
) -> type[BaseModel]:
    """Generate a derived DTO containing only the specified `fields` from `base_cls`."""
    picked_set = set(fields)
    unknown = picked_set - set(base_cls.model_fields.keys())
    if unknown:
        raise ValueError(f"PickDTO: unknown fields {sorted(unknown)} on {base_cls.__name__}")

    model_name = name or f"Pick{base_cls.__name__}"
    field_defs: dict[str, Any] = {}
    for f_name in fields:
        f_info = base_cls.model_fields[f_name]
        ann = f_info.annotation if f_info.annotation is not None else Any
        field_defs[f_name] = (ann, f_info)

    cfg = ConfigDict(**dict(base_cls.model_config))  # type: ignore[typeddict-item]
    derived: type[BaseModel] = create_model(
        model_name,
        __config__=cfg,
        **field_defs,
    )
    return derived


def OmitDTO(
    base_cls: type[BaseModel],
    fields: Sequence[str],
    *,
    name: str | None = None,
) -> type[BaseModel]:
    """Generate a derived DTO omitting the specified `fields` (e.g. `password_hash`)."""
    omitted_set = set(fields)
    remaining = [k for k in base_cls.model_fields if k not in omitted_set]
    model_name = name or f"Omit{base_cls.__name__}"
    return PickDTO(base_cls, remaining, name=model_name)
