"""Tests for NestAPI v3.0 Milestone 2: Super-Powered Prisma, DTO Helpers, & Typed Config."""

from __future__ import annotations

import contextlib
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from nestapi_framework import (
    AppFactory,
    BaseDataLoader,
    BaseRepository,
    ConfigModule,
    ConfigService,
    Controller,
    CursorPageQuery,
    Get,
    Injectable,
    Module,
    NotFoundException,
    PrismaModule,
    PrismaService,
    QueryProfilerInterceptor,
    RequestContext,
    Transactional,
    UseInterceptors,
)
from nestapi_framework.common import ConfigValidationException, Propagation
from nestapi_framework.config import parse_env_content
from nestapi_framework.database import (
    DevFallbackPrismaClient,
    FilterField,
    OffsetPageQuery,
    PrismaFactory,
    PrismaFilterSet,
    SearchField,
    Sequence,
    SortField,
)
from nestapi_framework.typing import OmitDTO, PartialDTO, PickDTO, RequestDTO, ResponseDTO


def test_request_dto_coercion_and_partial_pick_omit_helpers() -> None:
    class CreateAccountDTO(RequestDTO):
        external_id: uuid.UUID
        username: str = Field(..., min_length=3)
        joined_at: datetime
        password_hash: str

    uid = uuid.uuid4()
    acc = CreateAccountDTO.model_validate(
        {
            "externalId": str(uid),
            "username": "  shakib  ",
            "joinedAt": "2026-12-11T00:00:00Z",
            "passwordHash": "hashed_123",
        }
    )
    assert acc.external_id == uid
    assert acc.username == "shakib"
    assert acc.joined_at.year == 2026

    # PartialDTO makes all fields optional while preserving min_length constraint
    UpdateAccountDTO = PartialDTO(CreateAccountDTO)
    partial: Any = UpdateAccountDTO.model_validate({"username": "neo"})
    assert partial.username == "neo"
    assert partial.external_id is None

    # OmitDTO & PickDTO
    PublicAccountDTO = OmitDTO(CreateAccountDTO, ("password_hash",))
    assert "password_hash" not in PublicAccountDTO.model_fields
    assert "username" in PublicAccountDTO.model_fields

    LoginDTO = PickDTO(CreateAccountDTO, ("username",))
    assert list(LoginDTO.model_fields.keys()) == ["username"]

    # ResponseDTO safely ignores unexposed ORM columns
    class AccountView(ResponseDTO):
        username: str

    view = AccountView.model_validate({"username": "shakib", "password_hash": "secret"})
    assert view.model_dump() == {"username": "shakib"}


def test_enhanced_env_parser_and_typed_config_schema(tmp_path: Path) -> None:
    env_text = (
        "export BASE_HOST=api.nestapi.dev # inline comment\n"
        'API_URL="https://${BASE_HOST}/v3"\n'
        'MULTILINE_KEY="line1\nline2"\n'
        "MAX_WORKERS=8\n"
    )
    parsed = parse_env_content(env_text)
    assert parsed["BASE_HOST"] == "api.nestapi.dev"
    assert parsed["API_URL"] == "https://api.nestapi.dev/v3"
    assert parsed["MULTILINE_KEY"] == "line1\nline2"

    env_file = tmp_path / ".env.test"
    env_file.write_text(env_text, encoding="utf-8")

    class TypedSettings(BaseModel):
        base_host: str
        api_url: str
        max_workers: int

    cfg_mod = ConfigModule.for_root(
        env_file=str(env_file),
        schema=TypedSettings,
        export_to_environ=False,
    )

    @Module(imports=[cfg_mod])
    class RootMod:
        pass

    app = AppFactory.create(RootMod)
    settings = app.resolve(TypedSettings)
    assert settings.base_host == "api.nestapi.dev"
    assert settings.max_workers == 8
    assert app.resolve(ConfigService).get_int("MAX_WORKERS") == 8

    class MissingRequiredSettings(BaseModel):
        non_existent_secret_xyz: str

    with pytest.raises(ConfigValidationException, match="non_existent_secret_xyz"):
        ConfigModule.for_root(
            env_file=str(env_file),
            schema=MissingRequiredSettings,
            export_to_environ=False,
        )


def test_transactional_orchestrator_savepoints_and_commit_hooks() -> None:
    """Orchestrator without self._prisma attribute + Propagation.NESTED savepoints + on_commit."""
    committed_events: list[str] = []

    class CreateItem(RequestDTO):
        name: str
        price: float

    UpdateItem = PartialDTO(CreateItem)

    @Injectable()
    class ItemRepository(BaseRepository[dict[str, Any], CreateItem, BaseModel]):
        def __init__(self, prisma: PrismaService) -> None:
            super().__init__(prisma, "item")

    @Injectable()
    class AuditService:
        def __init__(self, repo: ItemRepository) -> None:
            self._repo = repo

        @Transactional(propagation=Propagation.NESTED)
        async def try_optional_bonus_item(self, should_fail: bool) -> None:
            await self._repo.create(CreateItem(name="BonusGift", price=0.0))
            if should_fail:
                raise ValueError("Bonus out of stock")

    @Injectable()
    class CheckoutOrchestrator:
        # Intentionally does NOT inject PrismaService on self!
        def __init__(self, repo: ItemRepository, audit: AuditService) -> None:
            self._repo = repo
            self._audit = audit

        @Transactional()
        async def checkout(
            self, *, fail_nested: bool = False, fail_outer: bool = False
        ) -> list[dict[str, Any]]:
            await self._repo.create(CreateItem(name="MacBook", price=2500.0))
            RequestContext.on_transaction_commit(lambda: committed_events.append("order.paid"))

            with contextlib.suppress(ValueError):
                await self._audit.try_optional_bonus_item(should_fail=fail_nested)

            if fail_outer:
                raise RuntimeError("Payment declined")

            return await self._repo.find_many()

    _ = UpdateItem

    @Module(
        imports=[
            PrismaModule.for_root(
                log_queries=True,
                client_factory=lambda: DevFallbackPrismaClient(),
            )
        ],
        providers=[ItemRepository, AuditService, CheckoutOrchestrator],
    )
    class CheckoutModule:
        pass

    app = AppFactory.create(CheckoutModule)
    orchestrator = app.resolve(CheckoutOrchestrator)
    repo = app.resolve(ItemRepository)

    import asyncio

    async def _exercise() -> None:
        # 1. Outer failure rolls back everything AND discards on_transaction_commit callback
        with pytest.raises(RuntimeError, match="Payment declined"):
            await orchestrator.checkout(fail_outer=True)
        assert await repo.count() == 0
        assert committed_events == []

        # 2. Nested savepoint failure rolls back ONLY BonusGift; MacBook commits + hook fires!
        persisted = await orchestrator.checkout(fail_nested=True, fail_outer=False)
        assert [r["name"] for r in persisted] == ["MacBook"]
        assert committed_events == ["order.paid"]

    asyncio.run(_exercise())


def test_soft_delete_multi_tenancy_filtering_pagination_and_profiler_headers() -> None:
    """Verify soft_delete, tenant_field, PrismaFilterSet, paginate(), Factory, and Profiler."""

    class CreateProductDTO(RequestDTO):
        name: str
        category: str
        price: float

    @Injectable()
    class ProductRepo(BaseRepository[dict[str, Any], CreateProductDTO, BaseModel]):
        def __init__(self, prisma: PrismaService) -> None:
            super().__init__(
                prisma,
                "product",
                soft_delete=True,
                tenant_field="tenant_id",
            )

    class ProductFilter(PrismaFilterSet):
        search: str | None = SearchField(fields=("name", "category"))
        min_price: float | None = FilterField(field="price", op="gte")
        sort: str | None = SortField(allowed=("price", "name"), default="-price")

    class ProductFactory(PrismaFactory[dict[str, Any]]):
        model_name = "product"
        name = Sequence(lambda n: f"Item-{n}")
        category = "tech"
        price = Sequence(lambda n: float(n * 100))

    @Controller("/products")
    @UseInterceptors(QueryProfilerInterceptor(max_queries=15))
    class ProductController:
        def __init__(self, repo: ProductRepo, prisma: PrismaService) -> None:
            self._repo = repo
            self._prisma = prisma

        @Get("/seed")
        async def seed(self) -> dict[str, int]:
            factory = ProductFactory(self._prisma)
            tid = RequestContext.get_tenant_id()
            await factory.create_batch(5, tenant_id=tid, deleted_at=None)
            return {"count": await self._repo.count()}

        @Get("/")
        async def list_paginated(
            self,
            page: int = 1,
            per_page: int = 2,
            filters: ProductFilter = Depends(),
        ) -> Any:
            return await self._repo.paginate(
                OffsetPageQuery(page=page, per_page=per_page),
                filters=filters,
            )

        @Get("/cursor")
        async def list_cursor(self, cursor: int | None = None, limit: int = 2) -> Any:
            return await self._repo.paginate(CursorPageQuery(cursor=cursor, limit=limit))

        @Get("/soft-delete/{item_id}")
        async def soft_del_cycle(self, item_id: int) -> dict[str, Any]:
            await self._repo.delete(item_id)
            visible_after_del = await self._repo.count()
            with_deleted_cnt = len(await self._repo.find_with_deleted())
            missing_raises = False
            try:
                await self._repo.find_one_or_fail(item_id)
            except NotFoundException:
                missing_raises = True
            await self._repo.restore(item_id)
            visible_after_restore = await self._repo.count()
            return {
                "visible_after_del": visible_after_del,
                "with_deleted_cnt": with_deleted_cnt,
                "missing_raises": missing_raises,
                "visible_after_restore": visible_after_restore,
            }

    @Module(
        imports=[
            PrismaModule.for_root(
                log_queries=True,
                client_factory=lambda: DevFallbackPrismaClient(),
            )
        ],
        controllers=[ProductController],
        providers=[ProductRepo],
    )
    class CatalogModule:
        pass

    app = AppFactory.create(CatalogModule)
    with TestClient(app.get_fastapi_instance()) as client:
        # Seed 5 products for tenant-A and 2 for tenant-B
        r_seed_a = client.get("/products/seed", headers={"X-Tenant-ID": "tenant-A"})
        assert r_seed_a.status_code == 200
        assert r_seed_a.json() == {"count": 5}
        # Verify QueryProfilerInterceptor headers injected on plain dict response!
        assert int(r_seed_a.headers["X-DB-Query-Count"]) >= 6
        assert "Server-Timing" in r_seed_a.headers

        # Tenant-B sees 0 of Tenant-A's products!
        r_list_b = client.get("/products/", headers={"X-Tenant-ID": "tenant-B"})
        assert r_list_b.status_code == 200
        assert r_list_b.json()["totalCount"] == 0

        # Filtered & sorted offset pagination on Tenant-A (300, 400, 500 sorted desc)
        r_page = client.get(
            "/products/?page=1&per_page=2&min_price=300&sort=-price",
            headers={"X-Tenant-ID": "tenant-A"},
        )
        assert r_page.status_code == 200
        body = r_page.json()
        assert body["totalCount"] == 3
        assert body["totalPages"] == 2
        assert body["hasMore"] is True
        assert [p["price"] for p in body["items"]] == [500.0, 400.0]

        # Cursor pagination
        r_cur1 = client.get("/products/cursor?limit=2", headers={"X-Tenant-ID": "tenant-A"}).json()
        assert len(r_cur1["items"]) == 2
        assert r_cur1["hasMore"] is True
        next_cur = r_cur1["nextCursor"]
        r_cur2 = client.get(
            f"/products/cursor?limit=2&cursor={next_cur}",
            headers={"X-Tenant-ID": "tenant-A"},
        ).json()
        assert len(r_cur2["items"]) == 2
        assert r_cur2["items"][0]["id"] != next_cur

        # Soft-delete & restore lifecycle
        first_id = r_cur1["items"][0]["id"]
        sd = client.get(
            f"/products/soft-delete/{first_id}",
            headers={"X-Tenant-ID": "tenant-A"},
        ).json()
        assert sd == {
            "visible_after_del": 4,
            "with_deleted_cnt": 5,
            "missing_raises": True,
            "visible_after_restore": 5,
        }


@pytest.mark.asyncio
async def test_dataloader_max_batch_size_chunking() -> None:
    chunks_seen: list[list[int]] = []

    class ChunkedLoader(BaseDataLoader[int, str]):
        max_batch_size = 3

        async def batch_load_fn(self, keys: list[int]) -> list[str]:
            chunks_seen.append(list(keys))
            return [f"v-{k}" for k in keys]

    loader = ChunkedLoader()
    out = await loader.load_many([1, 2, 3, 4, 5, 6, 7])
    assert out == ["v-1", "v-2", "v-3", "v-4", "v-5", "v-6", "v-7"]
    assert chunks_seen == [[1, 2, 3], [4, 5, 6], [7]]
