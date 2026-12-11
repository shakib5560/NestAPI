from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable
from typing import Any, ParamSpec, TypeVar

from nestapi_framework.common.enums import Propagation
from nestapi_framework.common.exceptions import NestAPIException
from nestapi_framework.concurrency.context import RequestContext, get_default_app_container
from nestapi_framework.database.prisma.service import PrismaService, get_latest_prisma_service

P = ParamSpec("P")
R = TypeVar("R")


def _find_prisma_service(instance: Any, attr_name: str | None) -> PrismaService:
    # 1. Explicit attribute name on instance
    if attr_name is not None:
        svc = getattr(instance, attr_name, None)
        if isinstance(svc, PrismaService):
            return svc
        raise NestAPIException(
            f"Attribute '{attr_name}' on {type(instance).__name__} is not a PrismaService."
        )

    # 2. Direct PrismaService attribute or nested repository `._prisma` attribute
    inst_vars = getattr(instance, "__dict__", {})
    for attr_val in inst_vars.values():
        if isinstance(attr_val, PrismaService):
            return attr_val
    for attr_val in inst_vars.values():
        nested = getattr(attr_val, "_prisma", None)
        if isinstance(nested, PrismaService):
            return nested

    # 3. Active RequestContext DI container resolution
    ctx = RequestContext.current_or_none()
    if ctx is not None and ctx.container is not None and ctx.root_module_ref is not None:
        try:
            resolved = ctx.container.resolve(PrismaService, ctx.root_module_ref)
            if isinstance(resolved, PrismaService):
                return resolved
        except Exception:
            pass

    # 4. Application-wide active container or latest registered PrismaService
    default_ctx = get_default_app_container()
    if default_ctx is not None:
        container, root_ref = default_ctx
        try:
            resolved = container.resolve(PrismaService, root_ref)
            if isinstance(resolved, PrismaService):
                return resolved
        except Exception:
            pass

    latest = get_latest_prisma_service()
    if latest is not None:
        return latest

    raise NestAPIException(
        f"@Transactional() on {type(instance).__name__} could not locate a PrismaService. "
        "How to fix: import PrismaModule.for_root() in your root @Module / NestAPI app."
    )


def _build_tx_kwargs(
    *,
    max_wait: int | None,
    timeout: int | None,
    isolation_level: str | None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if max_wait is not None:
        kwargs["max_wait"] = max_wait
    if timeout is not None:
        kwargs["timeout"] = timeout
    if isolation_level is not None:
        kwargs["isolation_level"] = isolation_level
    return kwargs


def Transactional(
    *,
    propagation: Propagation = Propagation.REQUIRED,
    isolation_level: str | None = None,
    max_wait: int | None = None,
    timeout: int | None = None,
    prisma_attr: str | None = None,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Execute an async service method inside a Prisma interactive transaction.

    Supports:
    - Container/context resolution of `PrismaService` (works on orchestrator/facade services)
    - `Propagation.REQUIRED` (join active tx or start new)
    - `Propagation.NESTED` (SQL `SAVEPOINT` inside active tx so inner failures can be caught)
    - `Propagation.REQUIRES_NEW` (independent transaction suspending the outer tx)
    - `RequestContext.on_transaction_commit(cb)` post-commit hooks
    - Per-transaction `asyncio.Lock` serialization for concurrent `AsyncTaskRunner` tasks
    """
    tx_kwargs = _build_tx_kwargs(
        max_wait=max_wait,
        timeout=timeout,
        isolation_level=isolation_level,
    )

    def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            if not args:
                raise NestAPIException("@Transactional() must decorate a bound instance method.")

            instance = args[0]
            prisma_service = _find_prisma_service(instance, prisma_attr)

            ctx_token = None
            if RequestContext.current_or_none() is None:
                ctx_token = RequestContext.init()

            try:
                active_tx = RequestContext.get_transaction()

                # Case 1: Join existing transaction (`REQUIRED`)
                if active_tx is not None and propagation == Propagation.REQUIRED:
                    return await func(*args, **kwargs)

                # Case 2: Nested SQL SAVEPOINT inside existing transaction (`NESTED`)
                if active_tx is not None and propagation == Propagation.NESTED:
                    ctx_data = RequestContext.current()
                    ctx_data.tx_savepoint_depth += 1
                    sp_name = f"nestapi_sp_{ctx_data.tx_savepoint_depth}"
                    exec_raw = getattr(active_tx, "execute_raw", None)
                    if callable(exec_raw):
                        await exec_raw(f"SAVEPOINT {sp_name}")
                    try:
                        result = await func(*args, **kwargs)
                    except Exception:
                        if callable(exec_raw):
                            await exec_raw(f"ROLLBACK TO SAVEPOINT {sp_name}")
                        raise
                    else:
                        if callable(exec_raw):
                            await exec_raw(f"RELEASE SAVEPOINT {sp_name}")
                        return result
                    finally:
                        ctx_data.tx_savepoint_depth -= 1

                # Case 3: Start a new outer (or `REQUIRES_NEW` suspended) interactive transaction
                ctx_data = RequestContext.current()
                saved_callbacks = list(ctx_data.on_commit_callbacks)
                saved_lock = ctx_data.tx_lock
                ctx_data.on_commit_callbacks.clear()

                tx_lock = asyncio.Lock()
                committed = False
                try:
                    async with prisma_service.client.tx(**tx_kwargs) as tx:
                        prev_tx = RequestContext.set_transaction(tx, lock=tx_lock)
                        try:
                            result = await func(*args, **kwargs)
                            committed = True
                            return result
                        finally:
                            RequestContext.set_transaction(prev_tx, lock=saved_lock)
                except Exception:
                    RequestContext.discard_commit_callbacks()
                    raise
                finally:
                    if committed:
                        await RequestContext.flush_commit_callbacks()
                    ctx_data.on_commit_callbacks.extend(saved_callbacks)
            finally:
                if ctx_token is not None:
                    RequestContext.reset(ctx_token)

        return wrapper

    return decorator
