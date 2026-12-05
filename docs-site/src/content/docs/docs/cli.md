---
title: CLI Reference
description: Complete reference for the NestAPI CLI — scaffold projects, generate apps, CRUD resources, services, and manage the database.
---

Installing `nestapi-framework` registers both `nestapi` and `nestapi-framework` console scripts.

```bash
nestapi --version
nestapi --help
```

---

## `nestapi new`

Scaffold a complete, runnable NestAPI project with the `src/` hybrid layout.

```bash
nestapi new <project-name> [--dir PATH] [--db sqlite|postgres|mysql] [--skip-install]
```

| Option | Default | Description |
|---|---|---|
| `--dir` | `.` | Parent directory to create the project in |
| `--db` | interactive | Database provider: `sqlite`, `postgres`, or `mysql` |
| `--skip-install` | false | Skip post-scaffold next-steps hint |

---

## `nestapi generate` (alias `nestapi g`)

Generate domain apps, CRUD resources, services, controllers, modules, and common cross-cutting components.

### App

```bash
nestapi g app orders
```

Creates `src/apps/orders/` (`__init__.py`, `app.py`, `controller.py`, `service.py`, `dto/`, `entities/`, `tests/`) and registers `OrdersApp` in `src/app.py`.

### Resource & Automatic CRUD

```bash
nestapi g resource products --crud
```

Creates `src/apps/products/` with full async CRUD endpoints (`POST /products/`, `GET /products/`, `GET /products/{item_id}`, `PATCH /products/{item_id}`, `DELETE /products/{item_id}`), Pydantic DTOs (`dto/create_product.py`, `dto/update_product.py`), entity (`entities/product.py`), `service.py`, `controller.py`, `app.py`, and `tests/test_products.py`.

Pass `--no-crud` to generate a minimal app without CRUD endpoints.

### Service

```bash
nestapi g service notifications
nestapi g service users/auth
```

Supports both top-level services and nested app services (e.g. `src/apps/users/auth_service.py`).

### Controller & Module

```bash
nestapi g controller users/profile
nestapi g module legacy_orders
```

### Common Cross-Cutting Components

When run inside a scaffolded project, these generate directly into `src/common/<type>s/` (or into `--path` if specified):

```bash
nestapi g guard jwt_auth
nestapi g middleware correlation
nestapi g interceptor logging
nestapi g pipe trim
nestapi g filter http_error
```

---

## `nestapi dev`

Start the Uvicorn development server. Automatically detects `src/main.py` (`--app-dir src`), `app/main.py`, or `main.py`.

```bash
nestapi dev [--host 127.0.0.1] [--port 8000] [--reload/--no-reload]
```

---

## `nestapi db`

Wrappers around the Python Prisma CLI (requires `pip install "nestapi-framework[prisma]"`):

```bash
nestapi db generate   # prisma generate
nestapi db migrate    # prisma migrate dev
nestapi db push       # prisma db push
nestapi db studio     # prisma studio
```

---

## `nestapi build`

Build wheel and source distributions using `python -m build`.
