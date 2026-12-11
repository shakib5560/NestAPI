---
title: Installation & Setup
description: Install nestapi-framework v3.0.0 and configure optional extras for Prisma ORM, JWT auth, fast JSON, and development tooling.
---

## Requirements

- **Python:** `3.11`, `3.12`, or `3.13`
- **Core runtime dependencies** (installed automatically): `fastapi>=0.110.0`, `uvicorn[standard]>=0.27.0`, `pydantic>=2.6.0`, `typer>=0.12.0`, `rich>=13.0.0`

## Install Core Package

```bash
pip install nestapi-framework
```

Verify the installation and CLI entrypoint:

```bash
nestapi --version
python -c "import nestapi_framework; print(nestapi_framework.__version__)"
```

## Optional Extras

| Extra | Command | What It Installs |
|---|---|---|
| Prisma ORM | `pip install "nestapi-framework[prisma]"` | `prisma>=0.13.0` (`prisma-client-py`) |
| JWT Auth | `pip install "nestapi-framework[jwt]"` | `PyJWT>=2.8.0` |
| Fast JSON | `pip install "nestapi-framework[fast]"` | `orjson>=3.10.0` (enables `NestAPI(fast_json=True)`) |
| Redis | `pip install "nestapi-framework[redis]"` | `redis>=5.0.0` |
| Everything | `pip install "nestapi-framework[all]"` | All optional runtime extras |
| Contributor Dev | `pip install -e ".[dev]"` | `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy` |

## Zero-Config Local Development

Every subsystem in NestAPI v3.0.0 ships with a **zero-dependency local/in-memory default** (`DevFallbackPrismaClient`, `InMemoryCacheBackend`, `InMemoryQueueBackend`, `ThrottlerService`, `LocalFileStorage`, `PasswordService` via stdlib `scrypt`), so you can scaffold and run a full project immediately before provisioning PostgreSQL or Redis.
