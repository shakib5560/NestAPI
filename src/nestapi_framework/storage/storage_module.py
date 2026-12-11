from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import anyio.to_thread

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import BadRequestException, NotFoundException
from nestapi_framework.common.interfaces import ValueProvider
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module


class StorageBackend(Protocol):
    """Pluggable async object storage backend (Local FS, S3, Cloudflare R2, GCS)."""

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> bool: ...

    async def exists(self, key: str) -> bool: ...

    def url(self, key: str) -> str: ...


class LocalFileStorage:
    """Path-traversal-safe local filesystem storage backend using AnyIO worker threads."""

    def __init__(self, base_dir: str | Path = "./storage", *, base_url: str = "/uploads") -> None:
        self._base_dir = Path(base_dir).resolve()
        self._base_url = base_url.rstrip("/")

    def _safe_path(self, key: str) -> Path:
        clean_key = key.lstrip("/")
        if not clean_key:
            raise BadRequestException("Storage key must not be empty")
        target = (self._base_dir / clean_key).resolve()
        try:
            target.relative_to(self._base_dir)
        except ValueError as exc:
            raise BadRequestException(f"Invalid storage path traversal in key '{key}'") from exc
        return target

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        _ = content_type
        target = self._safe_path(key)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await anyio.to_thread.run_sync(_write)
        return self.url(key)

    async def get(self, key: str) -> bytes:
        target = self._safe_path(key)
        if not target.is_file():
            raise NotFoundException(f"Stored object '{key}' not found")
        return await anyio.to_thread.run_sync(target.read_bytes)

    async def delete(self, key: str) -> bool:
        target = self._safe_path(key)

        def _unlink() -> bool:
            if target.is_file():
                target.unlink()
                return True
            return False

        return await anyio.to_thread.run_sync(_unlink)

    async def exists(self, key: str) -> bool:
        target = self._safe_path(key)
        return await anyio.to_thread.run_sync(target.is_file)

    def url(self, key: str) -> str:
        clean = key.lstrip("/")
        return f"{self._base_url}/{clean}"


@Injectable(scope=Scope.SINGLETON)
class StorageService:
    """High-level injectable file storage service delegating to a pluggable `StorageBackend`."""

    def __init__(self, backend: StorageBackend | None = None) -> None:
        self._backend: StorageBackend = backend or LocalFileStorage()

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        return await self._backend.put(key, data, content_type=content_type)

    async def get(self, key: str) -> bytes:
        return await self._backend.get(key)

    async def delete(self, key: str) -> bool:
        return await self._backend.delete(key)

    async def exists(self, key: str) -> bool:
        return await self._backend.exists(key)

    def url(self, key: str) -> str:
        return self._backend.url(key)


class StorageModule:
    """Dynamic module providing `StorageService` across the application."""

    @classmethod
    def for_root(
        cls,
        *,
        backend: StorageBackend | None = None,
        base_dir: str | Path = "./storage",
        base_url: str = "/uploads",
        is_global: bool = True,
    ) -> type[Any]:
        resolved = backend or LocalFileStorage(base_dir=base_dir, base_url=base_url)
        svc = StorageService(backend=resolved)

        @Module(
            providers=[ValueProvider(provide=StorageService, use_value=svc)],
            exports=[StorageService],
        )
        class _StorageDynamicModule:
            pass

        _StorageDynamicModule.__name__ = "StorageDynamicModule"
        if is_global:
            Global()(_StorageDynamicModule)
        return _StorageDynamicModule
