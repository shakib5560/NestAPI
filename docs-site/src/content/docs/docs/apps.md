---
title: Apps & Hybrid Architecture
description: Organize business domains with Django-inspired @App units and NestAPI.register_apps().
---

NestAPI combines **Django's domain-centric `apps/` organization** with **NestJS's dependency injection and cross-cutting `common/` layer**.

- **Apps (`src/apps/`)** own business domains (`users`, `products`, `orders`, `payments`).
- **Common (`src/common/`)** owns reusable cross-cutting concerns (`guards`, `middleware`, `interceptors`, `pipes`, `filters`, `decorators`, `exceptions`).
- **Database (`src/database/`)** centralizes Prisma client lifecycle management (`DatabaseService`).

## Defining an App (`@App`)

Every domain app lives in `src/apps/<name>/app.py` and uses the `@App` decorator:

```python
from nestapi_framework import App

from .controller import ProductsController
from .service import ProductsService


@App(
    name="products",
    tags=["Products"],
    controllers=[ProductsController],
    providers=[ProductsService],
    exports=[ProductsService],
)
class ProductsApp:
    """Products domain application."""
```

`@App` is fully compatible with `@Module` and `ModuleLoader`, meaning apps can import shared `@Module`s (like `ConfigModule` or `DatabaseModule`) and export providers cleanly.

## Registering Apps (`NestAPI`)

Register your domain apps centrally in `src/app.py`:

```python
from nestapi_framework import NestAPI

from apps.users.app import UsersApp
from apps.products.app import ProductsApp
from config.settings import config_module
from database.database import database_module

app = NestAPI(
    title="My API",
    version="0.1.0",
    imports=[config_module, database_module],
)

app.register_apps([
    UsersApp,
    ProductsApp,
])

fastapi_app = app.get_fastapi_instance()
```

### Duplicate Registration Protection

`NestAPI.register_app()` / `register_apps()` prevents registering the same app class twice or registering two apps with the same `name`, raising `NestAPIException` immediately at startup.

### Optional App Discovery

For larger projects, you can discover `@App`-decorated classes automatically with `discover_apps`:

```python
from nestapi_framework import NestAPI, discover_apps

app = NestAPI(title="My API")
app.register_apps(discover_apps("apps"))
```

## Generating Apps & CRUD Resources

```bash
# Generate a minimal app
nestapi g app orders

# Generate a full CRUD resource app
nestapi g resource products --crud

# Generate a nested service inside an existing app
nestapi g service users/auth
```
