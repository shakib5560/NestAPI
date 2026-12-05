---
title: Modules (@Module)
description: Organize your application into encapsulated feature modules with @Module.
---

Modules are the fundamental organizational unit in NestAPI. Every application has a root module (commonly `AppModule`) and any number of feature modules.

## `@Module` Decorator

```python
from nestapi_framework import Module


@Module(
    imports=[DatabaseModule, UsersModule],
    controllers=[OrdersController],
    providers=[OrdersService],
    exports=[OrdersService],
)
class OrdersModule:
    pass
```

### Encapsulation Rules

- **Own Providers**: Listed in `providers=[...]` are private to that module by default.
- **Exports**: Only tokens listed in `exports=[...]` are visible to other modules that import this module.
- **Re-exporting Modules**: You can re-export an imported module by listing the module class in `exports=[SharedModule]`.
- **Shared Singletons**: When two modules import `SharedModule`, they share the exact same `Scope.SINGLETON` instance owned by `SharedModule`.

## Circular Module Detection

`ModuleLoader` traverses the module graph in topological order during `AppFactory.create()` and raises `CircularDependencyException` with the full cycle path (e.g. `ModA -> ModB -> ModA`) if a circular import is detected.

## `@Global()` — Application-Wide Modules

Mark a module with `@Global()` so its `exports` are automatically visible in every other module without explicit `imports` declarations. This is the right choice for application-wide infrastructure like configuration or database connections.

```python
from nestapi_framework import Global, Injectable, Module


@Injectable()
class ConfigService:
    def get(self, key: str) -> str | None:
        import os
        return os.environ.get(key)


@Global()
@Module(providers=[ConfigService], exports=[ConfigService])
class CoreModule:
    pass
```

`ConfigService` is now injectable in `UsersModule`, `OrdersModule`, and any other module in the graph — without listing `CoreModule` in their `imports`.

Both stacking orders are supported:

```python
@Global()
@Module(...)   # @Global() outer — works

@Module(...)
@Global()      # @Module() outer — also works
```

### Precedence

A module's own provider always wins over a global export with the same token. Explicit-import exports take second priority. Global exports fill in the remaining gaps.

| Priority | Source |
|---|---|
| 1 (highest) | Module's own `providers` |
| 2 | Exported providers from explicit `imports` |
| 3 (lowest) | Exported providers from `@Global()` modules |

### Conflict Detection

If two `@Global()` modules export the same token, `AppFactory.create()` raises a `NestAPIException` with a clear message identifying both modules and the conflicting token.

### `is_global_module(cls) -> bool`

Inspect the global marker at runtime:

```python
from nestapi_framework import is_global_module

is_global_module(CoreModule)  # True
```

## `PrismaModule` and `ConfigModule` are Global by Default

Both `PrismaModule.for_root()` and `ConfigModule.for_root()` default to `is_global=True`, which applies `@Global()` automatically to the returned dynamic module. Import either once in `AppModule` and every feature module gets access:

```python
@Module(
    imports=[
        ConfigModule.for_root(),         # is_global=True by default
        PrismaModule.for_root(),         # is_global=True by default
        UsersModule,
        OrdersModule,
    ],
)
class AppModule:
    pass
# UsersModule and OrdersModule can inject ConfigService and PrismaService
# without listing the global modules in their own imports.
```

Pass `is_global=False` to opt into strict explicit-import discipline.
