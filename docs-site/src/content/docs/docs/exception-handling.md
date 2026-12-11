---
title: Exception Handling
description: Built-in HttpException hierarchy, framework diagnostics, @Catch ExceptionFilters, and global 422 validation error bridging.
---

## Built-In `HttpException` Hierarchy

Raise semantic HTTP exceptions anywhere inside controllers, services, guards, or pipes:

| Exception | HTTP Status |
|---|---|
| `BadRequestException` | `400 Bad Request` |
| `UnauthorizedException` | `401 Unauthorized` |
| `ForbiddenException` | `403 Forbidden` |
| `NotFoundException` | `404 Not Found` |
| `ConflictException` | `409 Conflict` |
| `PayloadTooLargeException` | `413 Payload Too Large` |
| `UnprocessableEntityException` | `422 Unprocessable Entity` |
| `TooManyRequestsException` | `429 Too Many Requests` (supports `retry_after=...`) |
| `InternalServerErrorException` | `500 Internal Server Error` |
| `ServiceUnavailableException` | `503 Service Unavailable` |
| `GatewayTimeoutException` | `504 Gateway Timeout` |

## Custom Exception Filters (`@Catch`)

Intercept specific domain exceptions or FastAPI's `RequestValidationError` (`422`) cleanly:

```python
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from nestapi_framework import Catch, ExceptionFilter, ExecutionContext

@Catch(RequestValidationError)
class ValidationErrorFilter(ExceptionFilter):
    async def catch(self, exception: Exception, context: ExecutionContext) -> JSONResponse:
        assert isinstance(exception, RequestValidationError)
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "statusCode": 422,
                "message": "Invalid request payload",
                "details": exception.errors(),
            },
        )
```

Register globally with `nest_app.use_global_filters(ValidationErrorFilter)` or per controller/method via `@UseFilters(...)`.

## Framework Diagnostic Exceptions

NestAPI v3.0.0 includes actionable fix hints on boot and DI errors:

- `ProviderNotFoundException` — identifies missing token, consumer class, and module name.
- `CircularDependencyException` — prints the full cycle path (`A -> B -> A`).
- `ScopeViolationException` — raised when `strict_scopes=True` catches a `SINGLETON -> REQUEST` captive dependency, or when a `Scope.REQUEST` provider is resolved outside a `RequestContext`.
- `ConfigValidationException` — lists missing or invalid typed environment variables at startup.
- `NPlusOneDetectedException` — raised by `QueryProfilerInterceptor(strict=True)` on duplicate query storms.
