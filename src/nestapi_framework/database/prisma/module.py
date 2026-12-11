from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from typing import Any

from nestapi_framework.common.interfaces import FactoryProvider, ValueProvider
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
        dev_fallback: bool = False,
        is_global: bool = True,
    ) -> type[Any]:
        """Configure and return a dynamic `@Module` exporting `PrismaService`."""
        config = PrismaConfig(
            datasource_url=datasource_url,
            log_queries=log_queries,
            client_factory=client_factory,
            dev_fallback=dev_fallback,
        )

        @Module(
            providers=[
                ValueProvider(provide=PrismaConfig, use_value=config),
                PrismaService,
            ],
            exports=[PrismaService, PrismaConfig],
        )
        class _PrismaDynamicModule:
            pass

        _PrismaDynamicModule.__name__ = "PrismaDynamicModule"

        if is_global:
            Global()(_PrismaDynamicModule)

        return _PrismaDynamicModule

    @classmethod
    def for_root_async(
        cls,
        *,
        use_factory: Callable[..., PrismaConfig | dict[str, Any]],
        imports: Sequence[Any] = (),
        inject: Sequence[Any] = (),
        is_global: bool = True,
    ) -> type[Any]:
        """Asynchronously configure `PrismaModule` from injected providers."""

        async def _cfg_factory(*deps: Any) -> PrismaConfig:
            raw = use_factory(*deps)
            res = await raw if inspect.isawaitable(raw) else raw
            if isinstance(res, PrismaConfig):
                return res
            return PrismaConfig(**res)

        @Module(
            imports=imports,
            providers=[
                FactoryProvider(
                    provide=PrismaConfig,
                    use_factory=_cfg_factory,
                    inject=inject,
                ),
                PrismaService,
            ],
            exports=[PrismaService, PrismaConfig],
        )
        class _PrismaAsyncDynamicModule:
            pass

        _PrismaAsyncDynamicModule.__name__ = "PrismaAsyncDynamicModule"

        if is_global:
            Global()(_PrismaAsyncDynamicModule)

        return _PrismaAsyncDynamicModule
