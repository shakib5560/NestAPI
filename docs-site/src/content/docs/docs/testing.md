---
title: Testing
description: Unit and integration testing with Test.create_testing_module(), provider/guard overrides, DevFallbackPrismaClient, and PrismaFactory.
---

## Isolated Testing Harness (`Test.create_testing_module`)

NestAPI v3.0.1 includes a NestJS-inspired fluent testing builder so you can isolate any `@App` or `@Module` and swap real external services or guards with mocks in a few lines:

```python
import pytest
from nestapi_framework import JwtAuthGuard, Test

class AllowAllGuard:
    async def can_activate(self, context) -> bool:
        return True

@pytest.mark.asyncio
async def test_orders_endpoint() -> None:
    module_ref = await (
        Test.create_testing_module(imports=[OrdersApp])
        .override_provider(PaymentGateway)
        .use_value(FakePaymentGateway())
        .override_guard(JwtAuthGuard)
        .use_value(AllowAllGuard())
        .compile()
    )

    service = module_ref.get(OrdersService)
    assert service is not None

    with module_ref.create_client() as client:
        resp = client.get("/orders/")
        assert resp.status_code == 200
```

## Fast Zero-DB Prisma Testing

Combine `DevFallbackPrismaClient` with `PrismaFactory` to test full repositories, `PrismaFilterSet` queries, soft-deletes, multi-tenancy, and `@Transactional(propagation=Propagation.NESTED)` savepoints in milliseconds with no live database container:

```python
from nestapi_framework import DevFallbackPrismaClient, PrismaModule

test_prisma = PrismaModule.for_root(
    log_queries=True,
    client_factory=lambda: DevFallbackPrismaClient(),
)
```

## Testing Checklist

```bash
# Run pytest suite (asyncio_mode = "auto")
pytest -v

# Strict static type verification
mypy src

# Lint & formatting check
ruff check . && ruff format --check .
```
