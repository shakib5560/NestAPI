---
title: Production Deployment
description: Deploy NestAPI v3.0.0 with Uvicorn workers, orjson fast serialization, Prisma migrations, and Kubernetes health probes.
---

## 1. Install Production Extras

```bash
pip install "nestapi-framework[prisma,jwt,fast]"
```

## 2. Enable High-Speed JSON & Health Probes

Enable `fast_json=True` (uses `ORJSONResponse` automatically when `orjson` is installed) and register `TerminusModule` for Kubernetes `/health/live` and `/health/ready` probes:

```python
from nestapi_framework import (
    MemoryHealthIndicator,
    NestAPI,
    PrismaHealthIndicator,
    TerminusModule,
)

nest_app = NestAPI(
    title="Production API",
    fast_json=True,
    strict_scopes=True,
    imports=[
        config_module,
        prisma_module,
        TerminusModule.for_root(
            indicators=[
                PrismaHealthIndicator(),
                MemoryHealthIndicator(max_rss_mb=1024.0),
            ]
        ),
    ],
)
fastapi_app = nest_app.get_fastapi_instance()
```

## 3. Apply Database Migrations & Launch Uvicorn

```bash
prisma generate
prisma migrate deploy
uvicorn main:fastapi_app --app-dir src --host 0.0.0.0 --port 8000 --workers 4 --proxy-headers
```

## 4. Multi-Worker Scaling Considerations

The built-in defaults (`InMemoryCacheBackend`, `InMemoryQueueBackend`, `ThrottlerService`, `WebSocketRoomManager`, `InMemoryTokenBlacklist`) are **process-local** and ideal for single-process deployments and local development.

For horizontally scaled multi-worker / multi-pod deployments:
- Pass a custom distributed implementation of `CacheBackend`, `QueueBackend`, `StorageBackend`, or `TokenBlacklist` into `CacheModule.for_root(backend=...)`, `QueueModule.for_root(backend=...)`, or `StorageModule.for_root(backend=...)`.
- **Planned (v3.1+):** Official built-in `RedisCacheBackend`, `RedisThrottlerBackend`, `RedisPubSubAdapter`, `S3StorageBackend`, and `nestapi start` / `nestapi g docker` commands.
