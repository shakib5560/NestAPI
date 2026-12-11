from __future__ import annotations

from collections.abc import Callable
from typing import Any, Generic, TypeVar, cast

from pydantic import BaseModel

from nestapi_framework.database.prisma.service import PrismaService, get_latest_prisma_service

TModel = TypeVar("TModel")


class Sequence:
    """Auto-incrementing value generator for `PrismaFactory` attributes.

    Example::

        email = Sequence(lambda n: f"user{n}@example.com")
    """

    def __init__(self, fn: Callable[[int], Any], *, start: int = 1) -> None:
        self._fn = fn
        self._current = start

    def next_value(self) -> Any:
        val = self._fn(self._current)
        self._current += 1
        return val

    def reset(self, start: int = 1) -> None:
        self._current = start


class PrismaFactory(Generic[TModel]):
    """Declarative model factory for database seeding (`nestapi db seed`) and pytest fixtures.

    Example::

        class UserFactory(PrismaFactory[User]):
            model_name = "user"
            schema = User
            name = Sequence(lambda n: f"User {n}")
            email = Sequence(lambda n: f"user{n}@example.com")
    """

    model_name: str = ""
    schema: type[Any] | None = None

    def __init__(self, prisma: PrismaService | None = None) -> None:
        self._prisma = prisma or get_latest_prisma_service()

    @classmethod
    def _collect_field_specs(cls) -> dict[str, Any]:
        reserved = {"model_name", "schema"}
        specs: dict[str, Any] = {}
        for base in reversed(cls.__mro__):
            if base in (object, PrismaFactory):
                continue
            for k, v in vars(base).items():
                if k.startswith("_") or k in reserved or callable(v) and hasattr(PrismaFactory, k):
                    continue
                if isinstance(v, (classmethod, staticmethod, property)):
                    continue
                specs[k] = v
        return specs

    @classmethod
    def build(cls, **overrides: Any) -> dict[str, Any]:
        """Build a record payload dictionary without persisting to Prisma."""
        data: dict[str, Any] = {}
        for field_name, spec in cls._collect_field_specs().items():
            if field_name in overrides:
                continue
            if isinstance(spec, Sequence):
                data[field_name] = spec.next_value()
            elif callable(spec):
                data[field_name] = spec()
            else:
                data[field_name] = spec
        data.update(overrides)
        return data

    async def create(self, **overrides: Any) -> TModel:
        """Persist a single generated record via `PrismaService` and validate against `schema`."""
        if self._prisma is None:
            self._prisma = get_latest_prisma_service()
        if self._prisma is None:
            raise RuntimeError("PrismaFactory requires an active PrismaService.")
        if not self.model_name:
            raise ValueError(f"{type(self).__name__} must define `model_name`.")

        payload = self.build(**overrides)
        delegate = getattr(self._prisma.active_client, self.model_name)
        record = await delegate.create(data=payload)
        if (
            self.schema is not None
            and isinstance(self.schema, type)
            and issubclass(self.schema, BaseModel)
        ):
            return cast(TModel, self.schema.model_validate(record, from_attributes=True))
        return cast(TModel, record)

    async def create_batch(self, count: int, **overrides: Any) -> list[TModel]:
        """Persist `count` generated records and return the created list."""
        results: list[TModel] = []
        for _ in range(count):
            results.append(await self.create(**overrides))
        return results
