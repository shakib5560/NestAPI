from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nestapi_framework.common.interfaces import ValueProvider
from nestapi_framework.database.prisma.service import PrismaConfig, PrismaService
from nestapi_framework.decorators.module import Global, Module


class PrismaModule:
    """Dynamic module providing and exporting `PrismaService`."""

    @classmethod
    def for_root(
        cls,
        datasource_url: str | None = None,
        log_queries: bool = False,
        *,
        client_factory: Callable[[], Any] | None = None,
        is_global: bool = True,
    ) -> type[Any]:
        """Configure and return a dynamic ``@Module`` exporting ``PrismaService``.

        Args:
            datasource_url: Optional Prisma datasource URL override.
            log_queries: When ``True``, query durations are recorded in
                ``RequestContext.query_metrics`` for every ``BaseRepository`` call.
            client_factory: Optional factory returning a pre-constructed Prisma
                client (useful in tests to inject a fake client).
            is_global: When ``True`` (the default) the returned module is decorated
                with ``@Global()``, making ``PrismaService`` available application-wide
                without each feature module needing to import ``PrismaModule``.
                Pass ``is_global=False`` to opt into the strict explicit-import model.
        """
        config = PrismaConfig(
            datasource_url=datasource_url,
            log_queries=log_queries,
            client_factory=client_factory,
        )

        @Module(
            providers=[
                ValueProvider(provide=PrismaConfig, use_value=config),
                PrismaService,
            ],
            exports=[PrismaService],
        )
        class _PrismaDynamicModule:
            pass

        _PrismaDynamicModule.__name__ = "PrismaDynamicModule"

        if is_global:
            Global()(_PrismaDynamicModule)

        return _PrismaDynamicModule
