---
title: Authentication & JWT
description: Optional JWT authentication module with JwtService and JwtAuthGuard.
---

NestAPI provides an optional, modular JWT authentication layer via `JwtModule`. It is intentionally **not enabled by default** — only projects that need JWT authentication import it.

## Installation

JWT support requires `PyJWT`:

```bash
pip install "nestapi-framework[jwt]"
# or
pip install PyJWT
```

The framework itself imports cleanly without `PyJWT`. Methods on `JwtService` raise `NestAPIException("PyJWT is not installed. Run: pip install PyJWT")` only when first called, so misconfigured environments give an actionable error at the point of use rather than at startup.

## `JwtModule.for_root()`

```python
from nestapi_framework import JwtModule, Module


@Module(
    imports=[JwtModule.for_root(secret="my-secret-key")],
)
class AuthModule:
    pass
```

```python
JwtModule.for_root(
    secret: str,
    algorithm: str = "HS256",
    access_expire_minutes: int = 30,
    refresh_expire_days: int = 7,
    is_global: bool = False,
) -> type[Any]
```

The returned dynamic module provides and exports `JwtService`, and registers `JwtAuthGuard` as a provider. Set `is_global=True` to broadcast `JwtService` application-wide without per-module imports.

### Reading the secret from `ConfigService`

```python
from nestapi_framework import ConfigService, JwtModule, Module


@Module(
    imports=[
        ConfigModule.for_root(),
        JwtModule.for_root(secret="placeholder"),  # secret overridden below
    ],
)
class AppModule:
    pass
```

A cleaner pattern uses a factory approach — configure `JwtModule` after resolving `ConfigService`:

```python
from nestapi_framework import ConfigModule, JwtModule, Module


config_mod = ConfigModule.for_root()

@Module(imports=[config_mod])
class AppModule:
    pass

# Or simply hardcode in development and use env-based config in deployment scripts.
```

## `JwtService`

```python
from nestapi_framework import Injectable, JwtService
```

### `create_access_token(payload: dict[str, Any]) -> str`

Creates a signed JWT with an `exp` claim (`access_expire_minutes` from configuration).

```python
token = jwt_service.create_access_token({"sub": "user-123", "role": "admin"})
```

### `create_refresh_token(payload: dict[str, Any]) -> str`

Creates a signed JWT with a longer expiry (`refresh_expire_days`).

```python
refresh = jwt_service.create_refresh_token({"sub": "user-123"})
```

### `decode_token(token: str) -> dict[str, Any]`

Verifies signature and expiry. Raises `UnauthorizedException("Invalid or expired token")` on any failure.

```python
payload = jwt_service.decode_token(raw_token)
user_id = payload["sub"]
```

## `JwtAuthGuard`

`JwtAuthGuard` implements `CanActivate`. It:

1. Reads the `Authorization` header expecting `Bearer <token>`.
2. Calls `JwtService.decode_token()`.
3. Stores the decoded payload in `request.state.user`.
4. Raises `UnauthorizedException` if the header is missing, malformed, or the token is invalid.

```python
from nestapi_framework import Controller, Get, JwtAuthGuard, UseGuards
from fastapi import Request


@Controller("/users", tags=["Users"])
class UsersController:
    @Get("/profile")
    @UseGuards(JwtAuthGuard)
    async def profile(self, request: Request) -> dict:
        return {"user": request.state.user}
```

Apply at the controller level to protect all routes in the class:

```python
@Controller("/admin", tags=["Admin"])
@UseGuards(JwtAuthGuard)
class AdminController:
    @Get("/stats")
    async def stats(self) -> dict:
        return {"total_users": 42}
```

## Full Example: Auth Module

```python
from nestapi_framework import (
    ConfigModule,
    Controller,
    Get,
    Injectable,
    JwtAuthGuard,
    JwtModule,
    JwtService,
    Module,
    Post,
    UnauthorizedException,
    UseGuards,
)
from fastapi import Request
from pydantic import BaseModel


class LoginDto(BaseModel):
    username: str
    password: str


@Injectable()
class AuthService:
    def __init__(self, jwt: JwtService) -> None:
        self._jwt = jwt

    def login(self, dto: LoginDto) -> dict:
        # Replace with real user lookup and password verification
        if dto.username == "admin" and dto.password == "secret":
            token = self._jwt.create_access_token({"sub": dto.username})
            return {"access_token": token, "token_type": "bearer"}
        raise UnauthorizedException("Invalid credentials")


@Controller("/auth", tags=["Auth"])
class AuthController:
    def __init__(self, auth_service: AuthService) -> None:
        self._auth = auth_service

    @Post("/login")
    async def login(self, body: LoginDto) -> dict:
        return self._auth.login(body)

    @Get("/me")
    @UseGuards(JwtAuthGuard)
    async def me(self, request: Request) -> dict:
        return {"user": request.state.user}


@Module(
    imports=[JwtModule.for_root(secret="change-me-in-production")],
    controllers=[AuthController],
    providers=[AuthService],
)
class AuthModule:
    pass
```

## Wiring into `AppModule`

```python
from nestapi_framework import ConfigModule, Module
from .auth_module import AuthModule
from .modules.users.users_module import UsersModule


@Module(imports=[ConfigModule.for_root(), AuthModule, UsersModule])
class AppModule:
    pass
```

## Security Notes

- Always load `JWT_SECRET` from `ConfigService.get_required("JWT_SECRET")` — never hardcode secrets in source files.
- Use HTTPS in production so Bearer tokens are not transmitted in plaintext.
- Consider short `access_expire_minutes` values (15–30 minutes) and longer `refresh_expire_days` for refresh flows.
- `JwtService.decode_token` validates the signature and `exp` claim automatically via `PyJWT`.
