---
title: Troubleshooting
description: Solutions for common DI, scope, Prisma, JWT, and configuration errors in NestAPI v3.0.0.
---

## `ProviderNotFoundException`

**Cause:** A controller or service requests a dependency not registered in its module's `providers`, not exported by an imported module, and not exported by a `@Global()` module.

**Fix:**
- Add the class to `providers=[...]` (and `exports=[...]` if consumed by another module).
- For string/symbol tokens, annotate the parameter with `Annotated[str, Inject("MY_TOKEN")]`.

## `ScopeViolationException`

**Cause:** Either:
1. A `Scope.SINGLETON` service depends on a `Scope.REQUEST` provider while `strict_scopes=True`, or
2. A `Scope.REQUEST` provider is resolved outside an active HTTP/WebSocket request or `RequestContext.init()`.

**Fix:** Mark the consumer `@Injectable(scope=Scope.REQUEST)` or wrap CLI/background execution in `RequestContext.init()`.

## `PyJWT is not installed`

**Cause:** `JwtService` requires the optional `jwt` extra.

**Fix:** Run `pip install "nestapi-framework[jwt]"`.

## `Invalid token type 'refresh': expected 'access' token`

**Cause:** A refresh token created by `JwtService.create_refresh_token()` was sent in the `Authorization: Bearer` header.

**Fix:** Present an access token from `create_access_token()`, or validate refresh tokens explicitly with `jwt_service.decode_refresh_token(token)` / `jwt_service.rotate_refresh_token(token)`.

## Prisma Client Not Generated

**Cause:** `prisma-client-py` has not generated the local client for your `prisma/schema.prisma`.

**Fix:** Install `pip install "nestapi-framework[prisma]"` and run `nestapi db generate && nestapi db push`. For local prototyping without a database binary, pass `PrismaModule.for_root(dev_fallback=True)`.

## `ConfigValidationException` at Startup

**Cause:** A required field on your `ConfigModule.for_root(schema=AppSettings)` Pydantic model is missing from `.env` and environment variables.

**Fix:** Check the listed field names in the exception message and add them to `.env` or your deployment environment.
