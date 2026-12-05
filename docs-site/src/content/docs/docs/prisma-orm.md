---
title: Prisma ORM & @Transactional
description: Lifecycle-managed PrismaService, Generic BaseRepository, and @Transactional Unit of Work.
---

Install Prisma support with:

```bash
pip install "nestapi-framework[prisma]"
```

## `PrismaModule.for_root()` & `PrismaService`

`PrismaModule.for_root()` registers and exports `PrismaService` (`Scope.SINGLETON`), which automatically connects on `on_module_init()` and disconnects on `on_application_shutdown()`.

By default `is_global=True`, so importing it once in `AppModule` makes `PrismaService` available in every feature module without repeating the import:

```python
from nestapi_framework import Module, PrismaModule
from .modules.users.users_module import UsersModule
from .modules.orders.orders_module import OrdersModule


@Module(
    imports=[
        PrismaModule.for_root(log_queries=True),  # is_global=True by default
        UsersModule,
        OrdersModule,
    ],
    # UsersModule and OrdersModule can inject PrismaService without importing PrismaModule
)
class AppModule:
    pass
```

```python
PrismaModule.for_root(
    datasource_url: str | None = None,
    log_queries: bool = False,
    *,
    client_factory: Callable[[], Any] | None = None,
    is_global: bool = True,
) -> type[Any]
```

Pass `is_global=False` to require feature modules to explicitly import `PrismaModule`.

## Generic `BaseRepository[TModel, TCreateDTO, TUpdateDTO]`

```python
from nestapi_framework import BaseRepository, Injectable, PrismaService


@Injectable()
class UserRepository(BaseRepository[User, CreateUserDTO, UpdateUserDTO]):
    def __init__(self, prisma: PrismaService) -> None:
        super().__init__(prisma, "user")
```

Provided async CRUD methods:
- `find_by_id(id_value, *, id_field="id", include=None, select=None)`
- `find_many(*, where=None, order=None, take=None, skip=None, cursor=None, include=None, select=None)`
- `create(data, *, include=None)`
- `update(id_value, data, *, id_field="id", include=None)`
- `delete(id_value, *, id_field="id")`
- `exists(where)`

## `@Transactional()` Unit of Work

`@Transactional()` opens a Prisma interactive transaction (`prisma.client.tx()`), propagates the transaction client via `RequestContext`, commits on success, and rolls back on any raised exception. Nested `@Transactional()` calls automatically participate in the active transaction:

```python
from nestapi_framework import Injectable, PrismaService, Transactional


@Injectable()
class BillingService:
    def __init__(self, prisma: PrismaService, users: UserRepository) -> None:
        self._prisma = prisma
        self._users = users

    @Transactional()
    async def onboard_user(self, dto: CreateUserDTO) -> User:
        return await self._users.create(dto)
```
