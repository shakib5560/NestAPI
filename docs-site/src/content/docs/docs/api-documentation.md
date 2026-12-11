---
title: API Documentation (OpenAPI)
description: Automatic OpenAPI 3.1 schema generation, Swagger UI, ReDoc, and guard-synthesized SecuritySchemes.
---

## Native FastAPI OpenAPI Preservation

Because [`RouterAdapter`](/docs/controllers) synthesizes exact Python function signatures (`__signature__` and `__annotations__`) for every `@Controller` method at boot time, FastAPI generates 100% accurate OpenAPI 3.1 schemas automatically:

- **Swagger UI:** `/docs`
- **ReDoc:** `/redoc`
- **Raw OpenAPI JSON:** `/openapi.json`

## Automatic Guard Security Scheme Synthesis

In NestAPI v3.0.0, guards can declare OpenAPI security metadata (`openapi_security_name` and `openapi_security_scheme`). Built-in guards ship with this pre-configured:

- `JwtAuthGuard` -> `BearerAuth` (`http` / `bearer` / `JWT`)
- `ApiKeyAuthGuard` -> `ApiKeyAuth` (`apiKey` in `X-API-Key` header)

When you attach `@UseGuards(JwtAuthGuard)` to a controller or route:
1. `RouterAdapter` automatically registers `BearerAuth` under `components.securitySchemes`.
2. Every protected endpoint automatically receives `"security": [{"BearerAuth": []}]` (enabling the **Authorize** lock button in Swagger UI).
3. Any route decorated with `@Public()` is automatically excluded from the security requirement.

## Hierarchical Tags & Versioning

Tags declared on `@App(tags=["Commerce"])` and `@Controller("/orders", tags=["Orders"], version="1")` merge cleanly in OpenAPI without duplicates, under `/api/v1/orders`.
