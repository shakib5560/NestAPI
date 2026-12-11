---
title: API Reference
description: Complete public symbol index exported from nestapi_framework v3.0.1.
---

All public symbols are importable directly from the top-level `nestapi_framework` package:

```python
from nestapi_framework import NestAPI, App, Controller, Get, Injectable, PrismaModule
```

## Core & DI (`nestapi_framework.core`, `common`, `decorators`)

- **Application:** `NestAPI`, `AppFactory`, `Application`, `discover_apps`, `RegisteredRouteInfo`
- **Modules & Apps:** `@App`, `@Module`, `@Global`, `DynamicModule`, `is_app`, `is_global_module`
- **IoC Providers:** `@Injectable`, `Scope` (`SINGLETON`, `REQUEST`, `TRANSIENT`), `ClassProvider`, `ValueProvider`, `FactoryProvider`, `ExistingProvider`, `Inject`, `InjectAll`, `DIContainer`, `ModuleLoader`, `CompiledInjectionPlan`
- **Routing & Versioning:** `@Controller(prefix, tags, version)`, `@Get`, `@Post`, `@Put`, `@Patch`, `@Delete`, `HttpMethod`
- **Parameter Decorators:** `CurrentUser`, `CurrentUserAs`, `OptionalUser`, `CurrentTenant`, `OptionalTenant`, `RequestId`, `ClientIp`, `UserAgent`, `create_param_decorator`
- **AOP & Middleware:** `@UseGuards`, `@UseInterceptors`, `@UsePipes`, `@UseFilters`, `@Catch`, `@SetMetadata`, `@Public`, `@Roles`, `@Permissions`, `@CheckPolicies`, `CanActivate`, `Interceptor`, `CallHandler`, `PipeTransform`, `ArgumentMetadata`, `ExceptionFilter`, `ExecutionContext`, `NestMiddleware`, `PureASGIMiddleware`, `MiddlewareConsumer`, `NestModule`, `PureASGIMiddlewareEngine`, `RadixPrefixTrie`
- **Lifecycle Hooks:** `OnModuleInit`, `OnApplicationBootstrap`, `OnModuleDestroy`, `BeforeApplicationShutdown`, `OnApplicationShutdown`

## Database & Prisma (`nestapi_framework.database`)

- `PrismaModule` (`for_root`, `for_root_async`), `PrismaConfig`, `PrismaService`, `PrismaClientProxy`, `DevFallbackPrismaClient`
- `@Transactional(propagation=Propagation.REQUIRED | NESTED | REQUIRES_NEW)`
- `BaseRepository` (with `soft_delete`, `tenant_field`, `paginate`, `find_one_or_fail`, `upsert`, `restore`, `force_delete`)
- `PrismaFilterSet`, `FilterField`, `SearchField`, `SortField`, `CursorPageQuery`, `OffsetPageQuery`, `PaginatedResponse`
- `BaseDataLoader`, `QueryProfilerInterceptor`, `PrismaFactory`, `Sequence`

## Auth, Config & DTOs (`auth`, `config`, `typing`)

- `JwtModule` (`for_root`, `for_root_async`), `JwtService`, `JwtAuthGuard`, `PasswordService`, `RolesGuard`, `PermissionsGuard`, `PoliciesGuard`, `ApiKeyAuthGuard`, `TokenBlacklist`, `InMemoryTokenBlacklist`
- `ConfigModule` (`for_root`, `for_root_async`), `ConfigService`, `JwtConfig`, `parse_env_content`, `parse_env_file`
- `BaseDTO`, `StrictDTO`, `ImmutableDTO`, `RequestDTO`, `ResponseDTO`, `PartialDTO`, `PickDTO`, `OmitDTO`, `ApiResponse`, `ErrorResponse`, `to_camel`

## Ecosystem Modules (`events`, `cache`, `throttler`, `websockets`, `streaming`, `schedule`, `queues`, `terminus`, `storage`, `admin`, `testing`, `cli`)

- **Events:** `EventEmitterModule`, `EventBus`, `EventEmitter`, `@OnEvent`
- **Cache & Idempotency:** `CacheModule`, `CacheService`, `CacheBackend`, `InMemoryCacheBackend`, `@Cacheable`, `@CacheEvict`, `IdempotencyInterceptor`, `@Idempotent`
- **Throttling:** `ThrottlerModule`, `ThrottlerService`, `ThrottlerGuard`, `@Throttle`, `@SkipThrottle`
- **Real-Time:** `@WebSocketGateway`, `@SubscribeMessage`, `OnGatewayConnection`, `OnGatewayDisconnect`, `WebSocketRoomManager`, `@Sse`, `SseEvent`, `sse_response`
- **Scheduling & Queues:** `ScheduleModule`, `SchedulerService`, `CronExpression`, `@Cron`, `@Interval`, `@TimeoutTask`, `QueueModule`, `QueueService`, `Job`, `@Processor`, `@Process`
- **Health, Storage & Admin:** `TerminusModule`, `HealthCheckService`, `PrismaHealthIndicator`, `MemoryHealthIndicator`, `StorageModule`, `StorageService`, `LocalFileStorage`, `AdminModule`, `@AdminResource`, `ModelAdmin`, `AdminRegistry`
- **Testing & CLI:** `Test`, `TestingModule`, `TestingModuleBuilder`, `@Command`, `BaseCommand`, `run_management_command`
