from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import NestAPIException
from nestapi_framework.common.lifecycle import OnApplicationShutdown, OnModuleInit
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.database.prisma.proxy import DevFallbackPrismaClient, PrismaClientProxy
from nestapi_framework.decorators.injectable import Injectable

logger = logging.getLogger("nestapi_framework.database.prisma")

_latest_prisma_service: PrismaService | None = None


def get_latest_prisma_service() -> PrismaService | None:
    """Return the most recently initialized `PrismaService` instance."""
    return _latest_prisma_service


@dataclass(frozen=True, slots=True)
class PrismaConfig:
    """Configuration options for `PrismaModule.for_root()`."""

    datasource_url: str | None = None
    log_queries: bool = False
    client_factory: Callable[[], Any] | None = None
    dev_fallback: bool = False


def _create_default_prisma_client(datasource_url: str | None, *, dev_fallback: bool) -> Any:
    try:
        from prisma import Prisma  # type: ignore[import-not-found]

        if datasource_url is not None:
            return Prisma(datasource={"url": datasource_url})
        return Prisma()
    except (ImportError, RuntimeError) as exc:
        if dev_fallback:
            logger.info(
                "Prisma client not generated/installed; using NestAPI in-memory dev fallback. "
                "Run `nestapi db generate` when ready for persistent DB queries."
            )
            return DevFallbackPrismaClient()
        raise NestAPIException(
            "prisma package is not installed or client not generated. "
            "Install with `pip install nestapi-framework[prisma]` and run `nestapi db generate`."
        ) from exc


@Injectable(scope=Scope.SINGLETON)
class PrismaService(OnModuleInit, OnApplicationShutdown):
    """Lifecycle-managed Prisma ORM client service with transaction & query-metrics support."""

    def __init__(self, config: PrismaConfig | None = None) -> None:
        global _latest_prisma_service
        self._config = config or PrismaConfig()
        if self._config.client_factory is not None:
            self._client: Any = self._config.client_factory()
        else:
            self._client = _create_default_prisma_client(
                self._config.datasource_url,
                dev_fallback=self._config.dev_fallback,
            )
        self._root_proxy = PrismaClientProxy(self._client, self)
        self._connected = False
        _latest_prisma_service = self

    @property
    def is_dev_fallback(self) -> bool:
        """Return `True` when operating on the in-memory `DevFallbackPrismaClient`."""
        return isinstance(self._client, DevFallbackPrismaClient)

    @property
    def client(self) -> Any:
        """Return the underlying raw Prisma client instance."""
        return self._client

    @property
    def active_client(self) -> PrismaClientProxy:
        """Return the instrumented `PrismaClientProxy` for the active transaction or root client."""
        tx = RequestContext.get_transaction()
        if tx is not None:
            if isinstance(tx, PrismaClientProxy):
                return tx
            return PrismaClientProxy(tx, self)
        return self._root_proxy

    @property
    def is_connected(self) -> bool:
        """Return whether the Prisma client is currently connected."""
        return self._connected

    async def on_module_init(self) -> None:
        """Connect to the database when the module initializes."""
        if not self._connected:
            await self._client.connect()
            self._connected = True

    async def on_application_shutdown(self) -> None:
        """Gracefully disconnect from the database during application shutdown."""
        if self._connected:
            await self._client.disconnect()
            self._connected = False

    def record_query(
        self,
        query: str,
        duration_ms: float,
        *,
        model: str | None = None,
        operation: str | None = None,
    ) -> None:
        """Record a query into the active `RequestContext` metrics if `log_queries` is enabled."""
        if not self._config.log_queries:
            return
        metrics = RequestContext.get_query_metrics()
        if metrics is not None:
            metrics.record(query, duration_ms, model=model, operation=operation)
