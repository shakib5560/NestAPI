from __future__ import annotations

import builtins
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request, Response, WebSocket
from starlette.types import ASGIApp, Receive, Send
from starlette.types import Scope as ASGIScope

from nestapi_framework.common.enums import ContextType, HttpMethod, Scope
from nestapi_framework.common.exceptions import NestAPIException


@dataclass(frozen=True, slots=True)
class HttpArgumentsHost:
    """HTTP-specific view of an `ExecutionContext`."""

    request: Request | None
    response: Response | None = None

    def get_request(self) -> Request:
        """Return the active HTTP `Request`, raising if not in an HTTP context."""
        if self.request is None:
            raise NestAPIException("No active HTTP Request in the current ExecutionContext.")
        return self.request

    def get_response(self) -> Response | None:
        """Return the active HTTP `Response` if available."""
        return self.response


@dataclass(frozen=True, slots=True)
class WsArgumentsHost:
    """WebSocket-specific view of an `ExecutionContext`."""

    client: WebSocket | None
    data: Any = None

    def get_client(self) -> WebSocket:
        """Return the active `WebSocket` connection."""
        if self.client is None:
            raise NestAPIException("No active WebSocket client in the current ExecutionContext.")
        return self.client

    def get_data(self) -> Any:
        """Return the incoming WebSocket frame payload."""
        return self.data


@dataclass(frozen=True, slots=True)
class RpcArgumentsHost:
    """RPC / Queue / Event view of an `ExecutionContext`."""

    data: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def get_data(self) -> Any:
        """Return the message/job payload."""
        return self.data

    def get_context(self) -> dict[str, Any]:
        """Return transport metadata."""
        return self.metadata


@dataclass(slots=True)
class ExecutionContext:
    """Multi-protocol context passed to Guards, Interceptors, and Exception Filters."""

    request: Any = None
    handler: Callable[..., Any] = lambda: None
    controller_cls: type[Any] = object
    kwargs: dict[str, Any] = field(default_factory=dict)
    context_type: str = ContextType.HTTP.value
    websocket: WebSocket | None = None
    data: Any = None
    response: Response | None = None

    def get_request(self) -> Request:
        """Return the current FastAPI/Starlette Request."""
        if self.request is None:
            raise NestAPIException(
                f"ExecutionContext of type '{self.context_type}' does not carry an HTTP Request."
            )
        req: Request = self.request
        return req

    def get_handler(self) -> Callable[..., Any]:
        """Return the target controller/gateway method."""
        return self.handler

    def get_class(self) -> type[Any]:
        """Return the target controller/gateway class."""
        return self.controller_cls

    def get_type(self) -> str:
        """Return the transport type (`'http'`, `'ws'`, `'sse'`, `'cli'`, `'queue'`, `'event'`)."""
        return self.context_type

    def switch_to_http(self) -> HttpArgumentsHost:
        """Switch to the HTTP arguments host."""
        return HttpArgumentsHost(request=self.request, response=self.response)

    def switch_to_ws(self) -> WsArgumentsHost:
        """Switch to the WebSocket arguments host."""
        return WsArgumentsHost(client=self.websocket, data=self.data)

    def switch_to_rpc(self) -> RpcArgumentsHost:
        """Switch to the RPC/Queue/Event arguments host."""
        return RpcArgumentsHost(data=self.data, metadata=self.kwargs)


class CanActivate(ABC):
    """Guard interface for authorization and pre-handler checks."""

    openapi_security_scheme: dict[str, Any] | None = None
    openapi_security_name: str | None = None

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


class PureASGIMiddleware(ABC):
    """Zero-overhead raw ASGI middleware interface for streaming-critical paths."""

    @abstractmethod
    async def __call__(
        self,
        scope: ASGIScope,
        receive: Receive,
        send: Send,
        next_app: ASGIApp,
    ) -> None:
        """Process raw ASGI events and delegate to `await next_app(scope, receive, send)`."""


MiddlewareSpec = (
    type[NestMiddleware] | NestMiddleware | type[PureASGIMiddleware] | PureASGIMiddleware
)


@dataclass(slots=True)
class MiddlewareConfig:
    """Internal representation of a middleware registration."""

    middlewares: tuple[MiddlewareSpec, ...]
    routes: list[str | type[Any]] = field(default_factory=list)
    excluded_routes: list[str] = field(default_factory=list)
    methods: tuple[str, ...] = ()


class MiddlewareRouteBuilder:
    """Fluent builder returned by `MiddlewareConsumer.apply(...)`."""

    def __init__(self, config: MiddlewareConfig) -> None:
        self._config = config

    def exclude(self, *routes: str) -> MiddlewareRouteBuilder:
        """Exclude specific path prefixes or exact paths from this middleware rule."""
        self._config.excluded_routes.extend(routes)
        return self

    def for_routes(
        self,
        *routes: str | type[Any],
        methods: Sequence[HttpMethod | str] = (),
    ) -> MiddlewareRouteBuilder:
        """Bind the applied middlewares to specific path prefixes, controllers, or HTTP methods."""
        self._config.routes.extend(routes)
        if methods:
            normalized = tuple(
                m.value if isinstance(m, HttpMethod) else str(m).upper() for m in methods
            )
            self._config.methods = normalized
        return self


class MiddlewareConsumer:
    """Allows modules to configure class-based middlewares in `configure(consumer)`."""

    def __init__(self) -> None:
        self._configs: list[MiddlewareConfig] = []

    def apply(self, *middlewares: MiddlewareSpec) -> MiddlewareRouteBuilder:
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
class Inject:
    """Annotation marker for injecting non-class tokens (`Annotated[T, Inject('TOKEN')]`)."""

    token: Any


@dataclass(frozen=True, slots=True)
class InjectAll:
    """Annotation marker for injecting multi-bound tokens (`Annotated[list[T], InjectAll(TOK)]`)."""

    token: Any


@dataclass(frozen=True, slots=True)
class ClassProvider:
    """Binds an interface/token to an implementation class."""

    provide: Any
    use_class: type[Any]
    scope: Scope | None = None
    multi: bool = False


@dataclass(frozen=True, slots=True)
class ValueProvider:
    """Binds a token to a static value or pre-constructed instance."""

    provide: Any
    use_value: Any
    multi: bool = False


@dataclass(frozen=True, slots=True)
class FactoryProvider:
    """Binds a token to a sync or async factory function with optional injected tokens."""

    provide: Any
    use_factory: Callable[..., Any]
    inject: Sequence[Any] = ()
    scope: Scope = Scope.SINGLETON
    multi: bool = False


@dataclass(frozen=True, slots=True)
class ExistingProvider:
    """Aliases `provide` token to an existing `use_existing` token without duplicating instances."""

    provide: Any
    use_existing: Any
    multi: bool = False


Provider = type[Any] | ClassProvider | ValueProvider | FactoryProvider | ExistingProvider


@dataclass(frozen=True, slots=True)
class DynamicModule:
    """Programmatic dynamic module descriptor (`for_root` / `for_root_async`)."""

    module: type[Any]
    imports: tuple[Any, ...] = ()
    controllers: tuple[type[Any], ...] = ()
    providers: tuple[Provider, ...] = ()
    exports: tuple[Any, ...] = ()
    gateways: tuple[type[Any], ...] = ()
    is_global: bool = False
