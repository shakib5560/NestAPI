from __future__ import annotations

import builtins
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request, Response

from nestapi_framework.common.enums import Scope


@dataclass(slots=True)
class ExecutionContext:
    """Context passed to Guards, Interceptors, and Exception Filters."""

    request: Request
    handler: Callable[..., Any]
    controller_cls: type[Any]
    kwargs: dict[str, Any] = field(default_factory=dict)

    def get_request(self) -> Request:
        """Return the current FastAPI/Starlette Request."""
        return self.request

    def get_handler(self) -> Callable[..., Any]:
        """Return the target controller method."""
        return self.handler

    def get_class(self) -> type[Any]:
        """Return the target controller class."""
        return self.controller_cls


class CanActivate(ABC):
    """Guard interface for authorization and pre-handler checks."""

    @abstractmethod
    async def can_activate(self, context: ExecutionContext) -> bool:
        """Return True to allow the request, or False (or raise) to deny it."""


class CallHandler(ABC):
    """Represents the next step in an interceptor pipeline."""

    @abstractmethod
    async def handle(self) -> Any:
        """Invoke the next interceptor or the route handler."""


class Interceptor(ABC):
    """Interceptor interface for pre/post handler execution."""

    @abstractmethod
    async def intercept(self, context: ExecutionContext, next_handler: CallHandler) -> Any:
        """Wrap execution around `await next_handler.handle()`."""


class ExceptionFilter(ABC):
    """Filter interface for centralized exception handling."""

    @abstractmethod
    async def catch(self, exception: Exception, context: ExecutionContext) -> Any:
        """Handle the raised exception and return a Response or JSON-serializable body."""


@dataclass(frozen=True, slots=True)
class ArgumentMetadata:
    """Metadata describing a controller method parameter passed to a Pipe."""

    type: str
    metatype: builtins.type[Any] | None = None
    data: str | None = None


class PipeTransform(ABC):
    """Pipe interface for transforming or validating controller handler arguments."""

    @abstractmethod
    async def transform(self, value: Any, metadata: ArgumentMetadata) -> Any:
        """Transform or validate `value` before it reaches the route handler."""


class NestMiddleware(ABC):
    """Class-based HTTP middleware interface."""

    @abstractmethod
    async def use(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Process the incoming request and delegate to `call_next(request)`."""


@dataclass(slots=True)
class MiddlewareConfig:
    """Internal representation of a middleware registration."""

    middlewares: tuple[type[NestMiddleware] | NestMiddleware, ...]
    routes: list[str | type[Any]] = field(default_factory=list)


class MiddlewareRouteBuilder:
    """Fluent builder returned by `MiddlewareConsumer.apply(...)`."""

    def __init__(self, config: MiddlewareConfig) -> None:
        self._config = config

    def for_routes(self, *routes: str | type[Any]) -> None:
        """Bind the applied middlewares to specific path prefixes or controller classes."""
        self._config.routes.extend(routes)


class MiddlewareConsumer:
    """Allows modules to configure class-based middlewares in `configure(consumer)`."""

    def __init__(self) -> None:
        self._configs: list[MiddlewareConfig] = []

    def apply(self, *middlewares: type[NestMiddleware] | NestMiddleware) -> MiddlewareRouteBuilder:
        """Register one or more middlewares to be applied."""
        config = MiddlewareConfig(middlewares=middlewares)
        self._configs.append(config)
        return MiddlewareRouteBuilder(config)

    @property
    def configs(self) -> list[MiddlewareConfig]:
        """Return all registered middleware configurations."""
        return self._configs


class NestModule(ABC):
    """Optional base class for modules that configure middlewares."""

    @abstractmethod
    def configure(self, consumer: MiddlewareConsumer) -> None:
        """Configure middlewares for this module."""


@dataclass(frozen=True, slots=True)
class ClassProvider:
    """Binds an interface/token to an implementation class."""

    provide: Any
    use_class: type[Any]
    scope: Scope | None = None


@dataclass(frozen=True, slots=True)
class ValueProvider:
    """Binds a token to a static value or pre-constructed instance."""

    provide: Any
    use_value: Any


@dataclass(frozen=True, slots=True)
class FactoryProvider:
    """Binds a token to a factory function with optional injected tokens."""

    provide: Any
    use_factory: Callable[..., Any]
    inject: Sequence[Any] = ()
    scope: Scope = Scope.SINGLETON


Provider = type[Any] | ClassProvider | ValueProvider | FactoryProvider
