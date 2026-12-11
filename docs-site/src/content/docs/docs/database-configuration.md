---
title: Database Configuration
description: Configure SQLite, PostgreSQL, or MySQL with PrismaModule.for_root(), for_root_async(), migrations, seeding, and zero-config dev fallback.
---

## Supported Databases

NestAPI integrates directly with **Prisma ORM** (`prisma-client-py`), supporting:

- **PostgreSQL** *(recommended for production)*
- **MySQL / MariaDB**
- **SQLite** *(zero-setup default for local prototyping)*

## Configuring `PrismaModule`

### Synchronous Setup (`for_root`)

```python
from nestapi_framework import NestAPI, PrismaModule

nest_app = NestAPI(
    title="My API",
    imports=[
        PrismaModule.for_root(
            log_queries=True,
            dev_fallback=True,  # Uses DevFallbackPrismaClient until `prisma generate` is run
            is_global=True,     # Default: PrismaService is injectable in every @App/@Module
        )
    ],
)
```

### Async DI Setup (`for_root_async`)

Inject `ConfigService` or a validated Pydantic settings schema to construct `PrismaConfig` dynamically at boot time:

```python
from nestapi_framework import ConfigModule, ConfigService, PrismaConfig, PrismaModule

prisma_mod = PrismaModule.for_root_async(
    imports=[ConfigModule.for_root()],
    inject=[ConfigService],
    use_factory=lambda cfg: PrismaConfig(
        datasource_url=cfg.get_required("DATABASE_URL"),
        log_queries=cfg.is_development,
    ),
)
```

## Database CLI Workflow

```bash
# Generate the typed async Prisma Python client
nestapi db generate

# Push schema changes directly during prototyping
nestapi db push

# Create and apply a versioned migration
nestapi db migrate

# Launch Prisma Studio visual browser
nestapi db studio

# Run prisma/seed.py inside the NestAPI DI container
nestapi db seed
```

## Seeding with `PrismaFactory`

Create `prisma/seed.py` using [`PrismaFactory`](/docs/prisma-orm):

```python
from nestapi_framework import PrismaFactory, PrismaService, Sequence

class UserFactory(PrismaFactory[dict]):
    model_name = "user"
    name = Sequence(lambda n: f"User {n}")
    email = Sequence(lambda n: f"user{n}@example.com")

async def seed(app) -> None:
    prisma = app.resolve(PrismaService)
    await UserFactory(prisma).create_batch(10)
```
