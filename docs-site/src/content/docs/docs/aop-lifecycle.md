---
title: Guards, Pipes, Interceptors & Filters
description: Aspect-Oriented Programming (AOP) primitives for auth, transformation, logging, and centralized error handling.
---

## Execution Order

Every request passes through `RouterAdapter` in a deterministic order:

`RequestContextMiddleware` → `NestMiddleware` → **Guards** → **Interceptors (pre)** → **Pipes** → **Controller Handler** → **Interceptors (post)** (or **Exception Filters** if an error is raised).

## Guards (`@UseGuards`, `CanActivate`, `@Public`, `@Roles`)

Guards determine whether a request is allowed to proceed. Return `True` to allow, `False` to raise `403 ForbiddenException`, or raise a custom `HttpException`:

```python
from nestapi_framework import CanActivate, ExecutionContext, Injectable, UnauthorizedException


@Injectable()
class ApiKeyGuard(CanActivate):
    async def can_activate(self, context: ExecutionContext) -> bool:
        if context.get_request().headers.get("X-API-Key") != "secret-key":
            raise UnauthorizedException("Invalid API key")
        return True
```

Apply with `@UseGuards(ApiKeyGuard)` on a controller class or route method, or globally via `app.use_global_guards(ApiKeyGuard)`.

## Interceptors (`@UseInterceptors`, `Interceptor`)

Interceptors wrap handler execution (`await next_handler.handle()`) for timing, logging, or response transformation:

```python
import time
from typing import Any
from nestapi_framework import CallHandler, ExecutionContext, Injectable, Interceptor


@Injectable()
class TimingInterceptor(Interceptor):
    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        start = time.perf_counter()
        result = await next_handler.handle()
        elapsed_ms = (time.perf_counter() - start) * 1000
        context.get_request().state.elapsed_ms = elapsed_ms
        return result
```

## Exception Filters (`@Catch`, `@UseFilters`)

Handle specific exception types cleanly across routes or controllers:

```python
from fastapi.responses import JSONResponse
from nestapi_framework import Catch, ExceptionFilter, ExecutionContext


@Catch(ValueError)
class ValueErrorFilter(ExceptionFilter):
    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"statusCode": 400, "message": str(exception)},
        )
```

Built-in HTTP exceptions: `HttpException`, `BadRequestException` (400), `UnauthorizedException` (401), `ForbiddenException` (403), `NotFoundException` (404), `ConflictException` (409), `UnprocessableEntityException` (422), `InternalServerErrorException` (500), and `GatewayTimeoutException` (504).

## Pipes (`@UsePipes`, `PipeTransform`)

Pipes transform or validate controller method arguments right before the handler runs:

```python
from typing import Any
from nestapi_framework import ArgumentMetadata, Injectable, PipeTransform


@Injectable()
class StripWhitespacePipe(PipeTransform):
    async def transform(self, value: Any, metadata: ArgumentMetadata) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value
```

Apply with `@UsePipes(StripWhitespacePipe)` on a controller or route method, or globally with `app.use_global_pipes(StripWhitespacePipe)`.

## Custom Metadata Decorators (`@Public`, `@Roles`, `@SetMetadata`)

Attach metadata to controllers or route methods and inspect it inside Guards or Interceptors:

```python
from nestapi_framework import Public, Roles, SetMetadata, get_roles, is_public
```

- `@Public()` — mark a route as publicly accessible (`is_public(context.get_handler())`).
- `@Roles("admin", "editor")` — attach required roles (`get_roles(context.get_handler())`).
- `@SetMetadata(key, value)` — attach arbitrary metadata (`get_custom_metadata(key, target)`).
