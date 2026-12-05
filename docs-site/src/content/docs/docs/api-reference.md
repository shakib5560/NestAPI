---
title: API Reference
description: Complete public symbol reference exported by nestapi_framework v0.2.0.
---

All primary symbols are exported from `nestapi_framework` (version `0.2.0`):

## Core & Decorators

- `NestAPI(*, title="NestAPI Application", version="0.1.0", imports=(), **fastapi_kwargs)`: `register_app()`, `register_apps()`, `register_shared_modules()`, `register_middleware()`, `use_global_guards()`, `use_global_interceptors()`, `use_global_filters()`, `use_global_pipes()`, `get_fastapi_instance()`, `resolve()`, `run()`
- `discover_apps(package_name="apps") -> list[type[Any]]`
- `@App(name=None, prefix="", description="", tags=(), imports=(), controllers=(), providers=(), exports=())`
- `AppFactory.create(root_module, *, title="NestAPI Application", version="0.1.0", **fastapi_kwargs) -> Application`
- `Application`: `get_fastapi_instance()`, `use_global_guards()`, `use_global_interceptors()`, `use_global_filters()`, `use_global_pipes()`, `resolve(token, module_cls=None)`, `run(host, port)`
- `DIContainer`: `resolve()`, `instantiate_class()`
- `@Module(imports=(), controllers=(), providers=(), exports=())`
- `@Global()` — mark a module's exports as application-wide
- `is_global_module(cls) -> bool` — inspect the global marker
- `@Injectable(scope=Scope.SINGLETON)`
- `@Controller(prefix="", *, tags=None)`
- `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete`
- `@UseGuards`, `@UseInterceptors`, `@UsePipes`, `@UseFilters`, `@Catch`
- `@Public()`, `@Roles(*roles)`, `@SetMetadata(key, value)`, `is_public()`, `get_roles()`, `get_custom_metadata()`

## Interfaces, Providers & Lifecycle

- `Scope` (`SINGLETON`, `REQUEST`, `TRANSIENT`), `HttpMethod`
- `ClassProvider`, `ValueProvider`, `FactoryProvider`
- `ExecutionContext`, `CanActivate`, `CallHandler`, `Interceptor`, `PipeTransform`, `ArgumentMetadata`, `ExceptionFilter`
- `NestMiddleware`, `MiddlewareConsumer`, `NestModule`
- `OnModuleInit`, `OnApplicationBootstrap`, `OnModuleDestroy`, `BeforeApplicationShutdown`, `OnApplicationShutdown`

## Configuration

- `ConfigModule.for_root(env_file=".env", is_global=True) -> type[Any]`
- `ConfigService`: `get(key, default)`, `get_int(key, default)`, `get_bool(key, default)`, `get_required(key)`, `is_production`, `is_development`
- `JwtConfig(secret, access_token_expire_minutes=30, refresh_token_expire_days=7)` — frozen dataclass

## Authentication & JWT

Requires `pip install "nestapi-framework[jwt]"` (`PyJWT`).

- `JwtModule.for_root(secret, algorithm="HS256", access_expire_minutes=30, refresh_expire_days=7, is_global=False) -> type[Any]`
- `JwtService`: `create_access_token(payload)`, `create_refresh_token(payload)`, `decode_token(token)`
- `JwtAuthGuard` — `CanActivate` guard extracting `Bearer` tokens; stores decoded payload in `request.state.user`

## Database & Optimization

- `PrismaModule.for_root(datasource_url=None, log_queries=False, *, client_factory=None, is_global=True) -> type[Any]`
- `PrismaConfig`, `PrismaService`, `Transactional`
- `BaseRepository[TModel, TCreateDTO, TUpdateDTO]`
- `BaseDataLoader[TKey, TValue]`
- `QueryProfilerInterceptor`, `NPlusOneDetectedException`
- `CursorPageQuery`, `PaginatedResponse[T]`

## Typing, Concurrency & Exceptions

- `BaseDTO`, `ImmutableDTO`, `ApiResponse[T]`, `ErrorResponse`, `to_camel`
- `RequestContext`, `RequestContextData`, `RequestContextMiddleware`, `QueryMetric`, `QueryMetrics`
- `AsyncTaskRunner`, `Timeout`, `Retry`, `RunInThreadPool`
- `NestAPIException`, `CircularDependencyException`, `ProviderNotFoundException`
- `HttpException`, `BadRequestException` (400), `UnauthorizedException` (401), `ForbiddenException` (403), `NotFoundException` (404), `ConflictException` (409), `UnprocessableEntityException` (422), `InternalServerErrorException` (500), `GatewayTimeoutException` (504)
