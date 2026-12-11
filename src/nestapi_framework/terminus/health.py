from __future__ import annotations

import asyncio
import resource
import sys
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import ServiceUnavailableException
from nestapi_framework.common.interfaces import ValueProvider
from nestapi_framework.database.prisma.service import PrismaService, get_latest_prisma_service
from nestapi_framework.decorators.controller import Controller
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import Public
from nestapi_framework.decorators.module import Global, Module
from nestapi_framework.decorators.routes import Get


@dataclass(frozen=True, slots=True)
class HealthIndicatorResult:
    """Result returned by a `HealthIndicator.check()` probe."""

    name: str
    status: str  # "up" | "down"
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, **self.details}


class HealthIndicator(ABC):
    """Base interface for pluggable Kubernetes/readiness health checks."""

    name: str = "custom"

    @abstractmethod
    async def check(self) -> HealthIndicatorResult:
        """Execute the health probe and return a `HealthIndicatorResult`."""


class PrismaHealthIndicator(HealthIndicator):
    """Probes database connectivity via `PrismaService` (`SELECT 1`)."""

    name = "database"

    def __init__(self, prisma: PrismaService | None = None) -> None:
        self._prisma = prisma

    async def check(self) -> HealthIndicatorResult:
        svc = self._prisma or get_latest_prisma_service()
        if svc is None:
            return HealthIndicatorResult(
                name=self.name,
                status="down",
                details={"error": "PrismaService not registered"},
            )
        try:
            query_raw = getattr(svc.client, "query_raw", None)
            if callable(query_raw):
                await query_raw("SELECT 1")
            return HealthIndicatorResult(
                name=self.name,
                status="up",
                details={"connected": svc.is_connected, "devFallback": svc.is_dev_fallback},
            )
        except Exception as exc:
            return HealthIndicatorResult(
                name=self.name,
                status="down",
                details={"error": str(exc)},
            )


class MemoryHealthIndicator(HealthIndicator):
    """Verifies process resident set size (RSS) stays below `max_rss_mb`."""

    name = "memory"

    def __init__(self, *, max_rss_mb: float = 1024.0) -> None:
        self._max_rss_mb = max_rss_mb

    async def check(self) -> HealthIndicatorResult:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        # Linux reports ru_maxrss in KB; macOS in bytes
        rss_mb = (
            usage.ru_maxrss / (1024.0 * 1024.0)
            if sys.platform == "darwin"
            else (usage.ru_maxrss / 1024.0)
        )
        status = "up" if rss_mb <= self._max_rss_mb else "down"
        return HealthIndicatorResult(
            name=self.name,
            status=status,
            details={"rssMb": round(rss_mb, 2), "limitMb": self._max_rss_mb},
        )


@Injectable(scope=Scope.SINGLETON)
class HealthCheckService:
    """Runs registered `HealthIndicator` probes concurrently and aggregates status."""

    def __init__(self, indicators: Sequence[HealthIndicator] = ()) -> None:
        self._indicators: list[HealthIndicator] = list(indicators)

    def add_indicator(self, indicator: HealthIndicator) -> None:
        self._indicators.append(indicator)

    async def check(
        self,
        indicators: Sequence[HealthIndicator] | None = None,
    ) -> dict[str, Any]:
        """Run indicators concurrently; raise `ServiceUnavailableException` (503) if any fail."""
        targets = list(indicators) if indicators is not None else self._indicators
        results = await asyncio.gather(*(ind.check() for ind in targets))

        info: dict[str, Any] = {}
        errors: dict[str, Any] = {}
        details: dict[str, Any] = {}

        for res in results:
            entry = res.to_dict()
            details[res.name] = entry
            if res.status == "up":
                info[res.name] = entry
            else:
                errors[res.name] = entry

        payload: dict[str, Any] = {
            "status": "ok" if not errors else "error",
            "info": info,
            "error": errors,
            "details": details,
        }
        if errors:
            raise ServiceUnavailableException(payload)
        return payload


class TerminusModule:
    """Dynamic module mounting `/health`, `/health/live`, and `/health/ready` endpoints."""

    @classmethod
    def for_root(
        cls,
        *,
        indicators: Sequence[HealthIndicator] = (),
        prefix: str = "/health",
        is_global: bool = True,
    ) -> type[Any]:
        svc = HealthCheckService(indicators=indicators)

        @Controller(prefix, tags=["Health"])
        @Public()
        class HealthController:
            def __init__(self, health: HealthCheckService) -> None:
                self._health = health

            @Get("/")
            async def overall(self) -> dict[str, Any]:
                return await self._health.check()

            @Get("/live")
            async def liveness(self) -> dict[str, str]:
                return {"status": "ok"}

            @Get("/ready")
            async def readiness(self) -> dict[str, Any]:
                return await self._health.check()

        @Module(
            controllers=[HealthController],
            providers=[ValueProvider(provide=HealthCheckService, use_value=svc)],
            exports=[HealthCheckService],
        )
        class _TerminusDynamicModule:
            pass

        _TerminusDynamicModule.__name__ = "TerminusDynamicModule"
        if is_global:
            Global()(_TerminusDynamicModule)
        return _TerminusDynamicModule
