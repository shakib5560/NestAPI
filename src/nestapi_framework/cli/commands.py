from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from nestapi_framework.common.exceptions import NestAPIException
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.core.application import Application, NestAPI

T = TypeVar("T", bound=type[Any])

COMMAND_METADATA_KEY = "__nestapi_command__"


@dataclass(frozen=True, slots=True)
class CommandMetadata:
    """Metadata attached to a DI-managed CLI `@Command` class."""

    name: str
    help: str = ""


_COMMAND_REGISTRY: dict[str, type[Any]] = {}


class BaseCommand(ABC):
    """Base class for Django-inspired management commands executed with full NestAPI DI."""

    @abstractmethod
    async def run(self, *args: str, **options: Any) -> Any:
        """Execute the management command."""


def Command(name: str, *, help: str = "") -> Callable[[T], T]:
    """Register a class as a NestAPI management command runnable via `nestapi run <name>`."""

    def decorator(cls: T) -> T:
        setattr(cls, COMMAND_METADATA_KEY, CommandMetadata(name=name, help=help))
        _COMMAND_REGISTRY[name] = cls
        return cls

    return decorator


def get_command_metadata(cls: Any) -> CommandMetadata | None:
    meta: CommandMetadata | None = getattr(cls, COMMAND_METADATA_KEY, None)
    return meta


def get_registered_commands() -> dict[str, type[Any]]:
    """Return a copy of all globally registered `@Command` classes."""
    return dict(_COMMAND_REGISTRY)


async def run_management_command(
    command_name: str,
    app_or_nest: Application | NestAPI,
    *,
    args: Sequence[str] = (),
    options: dict[str, Any] | None = None,
) -> Any:
    """Boot the NestAPI application lifespan, instantiate `@Command` with DI, and execute it."""
    app = app_or_nest.build() if isinstance(app_or_nest, NestAPI) else app_or_nest

    # Find command class from global registry or loaded module providers
    cmd_cls: type[Any] | None = _COMMAND_REGISTRY.get(command_name)
    cmd_mod_ref = app._root_module_ref

    for mod_ref in app.modules:
        for tok in mod_ref.own_providers:
            meta = get_command_metadata(tok)
            if meta is not None and meta.name == command_name:
                cmd_cls = tok
                cmd_mod_ref = mod_ref
                break

    if cmd_cls is None:
        available = sorted(_COMMAND_REGISTRY.keys())
        raise NestAPIException(
            f"Management command '{command_name}' not found. "
            f"Available commands: {available or ['(none)']}."
        )

    fastapi_app = app.get_fastapi_instance()
    lifespan = fastapi_app.router.lifespan_context
    async with lifespan(fastapi_app):
        token = RequestContext.init(
            container=app.container,
            root_module_ref=app._root_module_ref,
        )
        try:
            if cmd_cls in cmd_mod_ref.visible_providers:
                cmd_inst = await app.container.aresolve(cmd_cls, cmd_mod_ref)
            else:
                cmd_inst = await app.container.ainstantiate_class(cmd_cls, cmd_mod_ref)
            raw = cmd_inst.run(*args, **(options or {}))
            return await raw if inspect.isawaitable(raw) else raw
        finally:
            RequestContext.reset(token)
