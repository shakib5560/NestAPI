---
title: Configuration & Environment Variables
description: Centralized environment configuration with ConfigModule and ConfigService.
---

NestAPI ships `ConfigModule` and `ConfigService` as a built-in, zero-extra-dependency configuration system. It reads from a `.env` file and from real environment variables (`os.environ` always wins over `.env`).

## Installation

`ConfigModule` is included in the core package — no additional install required.

```bash
pip install nestapi-framework
```

## Quick Start

Import `ConfigModule` once in your root module. Because it defaults to `is_global=True`, `ConfigService` becomes injectable in every feature module automatically.

```python
from nestapi_framework import ConfigModule, Module


@Module(imports=[ConfigModule.for_root(env_file=".env")])
class AppModule:
    pass
```

Inject `ConfigService` wherever you need it:

```python
from nestapi_framework import ConfigService, Injectable


@Injectable()
class DatabaseService:
    def __init__(self, config: ConfigService) -> None:
        self._url = config.get_required("DATABASE_URL")
```

## `ConfigModule.for_root()`

```python
ConfigModule.for_root(
    env_file: str = ".env",
    is_global: bool = True,
) -> type[Any]
```

Returns a dynamic `@Module` that provides and exports `ConfigService`. When `is_global=True` (the default), the module's exports propagate to every module in the application graph without needing to list it in each module's `imports`.

Pass `is_global=False` to enforce explicit-import discipline:

```python
# Strict per-module opt-in
@Module(imports=[ConfigModule.for_root(is_global=False)])
class UsersModule:
    pass
```

## `ConfigService` API

### `get(key, default=None) -> str | None`

Returns the value of an environment variable, or `default` if not set.

```python
debug = config.get("APP_DEBUG")          # str | None
host = config.get("APP_HOST", "0.0.0.0") # str
```

### `get_int(key, default=None) -> int | None`

Parses the value as an integer. Returns `default` on a missing or non-numeric value.

```python
port = config.get_int("APP_PORT", 8000)
```

### `get_bool(key, default=None) -> bool | None`

Truthy values: `"1"`, `"true"`, `"yes"`, `"on"` (case-insensitive).  
All other values are `False`.

```python
debug = config.get_bool("APP_DEBUG", False)
```

### `get_required(key) -> str`

Returns the value or raises `NestAPIException` with a clear message if the key is absent.

```python
secret = config.get_required("JWT_SECRET")
# Raises: NestAPIException("Required environment variable 'JWT_SECRET' is not set.")
```

### `is_production` / `is_development`

Convenience properties that inspect `APP_ENV`.

```python
if config.is_production:
    ...  # APP_ENV == "production"
if config.is_development:
    ...  # APP_ENV == "development" or not set
```

## `.env` File Format

`ConfigService` loads the named file on construction using a simple built-in parser:
- Lines beginning with `#` are comments.
- Blank lines are skipped.
- Values may be optionally quoted with `"` or `'` (stripped automatically).
- Real environment variables always take precedence over `.env` values.

```dotenv
APP_NAME=my-service
APP_ENV=development
APP_DEBUG=true
APP_HOST=127.0.0.1
APP_PORT=8000

DATABASE_URL="postgresql://user:pass@localhost:5432/mydb"

JWT_SECRET="change-me-in-production"
JWT_ACCESS_TOKEN_EXPIRE=30
JWT_REFRESH_TOKEN_EXPIRE=7
```

## `JwtConfig` Value Object

`JwtConfig` is a typed frozen dataclass for passing JWT settings between services:

```python
from nestapi_framework import JwtConfig

cfg = JwtConfig(
    secret="my-secret",
    access_token_expire_minutes=30,
    refresh_token_expire_days=7,
)
```

## Example: Reading Database URL

```python
from nestapi_framework import ConfigService, Injectable, Module, PrismaModule


@Injectable()
class AppBootstrap:
    def __init__(self, config: ConfigService) -> None:
        db_url = config.get_required("DATABASE_URL")
        self._prisma_module = PrismaModule.for_root(datasource_url=db_url)
```

## Best Practices

- Keep `.env` files out of version control (add `.env` to `.gitignore`).
- Commit `.env.example` with placeholder values so contributors know which variables to set.
- Use `get_required` for variables that must be present in production; a startup-time `NestAPIException` is better than a runtime `KeyError` buried deep in a request handler.
- Never log or return raw secret values from `ConfigService`.
