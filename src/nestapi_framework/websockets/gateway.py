from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar, runtime_checkable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from nestapi_framework.common.enums import ContextType, Scope
from nestapi_framework.common.exceptions import (
    ForbiddenException,
    HttpException,
    UnauthorizedException,
)
from nestapi_framework.common.interfaces import (
    ArgumentMetadata,
    CallHandler,
    CanActivate,
    ExceptionFilter,
    ExecutionContext,
    Interceptor,
    PipeTransform,
)
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.core.container import DIContainer
from nestapi_framework.core.module_loader import ModuleRef
from nestapi_framework.core.router_adapter import (
    RegisteredRouteInfo,
    _FunctionCallHandler,
    _maybe_await,
    _resolve_component,
    _resolve_hints_with_extras,
)
from nestapi_framework.decorators._localns import capture_localns
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import (
    get_catch_metadata,
    get_filters_metadata,
    get_guards_metadata,
    get_interceptors_metadata,
    get_pipes_metadata,
)

T = TypeVar("T", bound=type[Any])
F = TypeVar("F", bound=Callable[..., Any])

WS_GATEWAY_METADATA_KEY = "__nestapi_ws_gateway__"
WS_SUBSCRIBE_METADATA_KEY = "__nestapi_ws_subscribe__"


@dataclass(frozen=True, slots=True)
class WebSocketGatewayMetadata:
    """Metadata attached to a `@WebSocketGateway` class."""

    path: str = "/ws"
    namespace: str = ""


def WebSocketGateway(
    path: str = "/ws",
    *,
    namespace: str = "",
) -> Callable[[T], T]:
    """Declare an OOP WebSocket gateway supporting Guards, Interceptors, Pipes, Filters, and DI."""
    norm_path = "/" + path.strip("/") if path.strip("/") else "/ws"
    norm_ns = ("/" + namespace.strip("/")) if namespace.strip("/") else ""
    full_path = f"{norm_ns}{norm_path}" if norm_ns else norm_path

    def decorator(cls: T) -> T:
        setattr(
            cls,
            WS_GATEWAY_METADATA_KEY,
            WebSocketGatewayMetadata(path=full_path, namespace=norm_ns),
        )
        capture_localns(cls)
        return cls

    return decorator


def SubscribeMessage(event: str) -> Callable[[F], F]:
    """Bind a `@WebSocketGateway` method to incoming JSON frames with `{"event": "<event>"}`."""

    def decorator(func: F) -> F:
        setattr(func, WS_SUBSCRIBE_METADATA_KEY, event)
        return func

    return decorator


def is_websocket_gateway(cls: Any) -> bool:
    """Return `True` if `cls` is decorated with `@WebSocketGateway`."""
    return isinstance(cls, type) and hasattr(cls, WS_GATEWAY_METADATA_KEY)


def get_websocket_gateway_metadata(cls: type[Any]) -> WebSocketGatewayMetadata | None:
    meta: WebSocketGatewayMetadata | None = getattr(cls, WS_GATEWAY_METADATA_KEY, None)
    return meta


@runtime_checkable
class OnGatewayConnection(Protocol):
    """Lifecycle hook called after a WebSocket client passes guards and connects."""

    async def handle_connection(self, client: WebSocket) -> None: ...


@runtime_checkable
class OnGatewayDisconnect(Protocol):
    """Lifecycle hook called when a WebSocket client disconnects."""

    async def handle_disconnect(self, client: WebSocket) -> None: ...


@Injectable(scope=Scope.SINGLETON)
class WebSocketRoomManager:
    """In-memory room pub/sub manager for `@WebSocketGateway` broadcasting."""

    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = {}
        self._client_rooms: dict[WebSocket, set[str]] = {}

    def join_room(self, room: str, client: WebSocket) -> None:
        self._rooms.setdefault(room, set()).add(client)
        self._client_rooms.setdefault(client, set()).add(room)

    def leave_room(self, room: str, client: WebSocket) -> None:
        members = self._rooms.get(room)
        if members is not None:
            members.discard(client)
            if not members:
                self._rooms.pop(room, None)
        c_rooms = self._client_rooms.get(client)
        if c_rooms is not None:
            c_rooms.discard(room)

    def leave_all(self, client: WebSocket) -> None:
        rooms = list(self._client_rooms.pop(client, ()))
        for room in rooms:
            self.leave_room(room, client)

    def get_room_clients(self, room: str) -> tuple[WebSocket, ...]:
        return tuple(self._rooms.get(room, ()))

    async def broadcast_to_room(
        self,
        room: str,
        event: str,
        data: Any,
        *,
        exclude: WebSocket | None = None,
    ) -> int:
        sent = 0
        payload = {"event": event, "data": data}
        for member in list(self._rooms.get(room, ())):
            if member is exclude:
                continue
            try:
                await member.send_json(payload)
                sent += 1
            except Exception:
                self.leave_all(member)
        return sent


def mount_websocket_gateway(
    fastapi_app: FastAPI,
    gateway_cls: type[Any],
    module_ref: ModuleRef,
    container: DIContainer,
    *,
    global_guards: Sequence[type[CanActivate] | CanActivate] = (),
    global_interceptors: Sequence[type[Interceptor] | Interceptor] = (),
    global_filters: Sequence[type[ExceptionFilter] | ExceptionFilter] = (),
    global_pipes: Sequence[type[PipeTransform] | PipeTransform] = (),
) -> RegisteredRouteInfo:
    """Mount a `@WebSocketGateway` class onto `fastapi_app` with full AOP & DI support."""
    gw_meta = get_websocket_gateway_metadata(gateway_cls)
    if gw_meta is None:
        raise ValueError(f"Class '{gateway_cls.__name__}' is not decorated with @WebSocketGateway.")

    gw_guards = get_guards_metadata(gateway_cls)
    gw_interceptors = get_interceptors_metadata(gateway_cls)
    gw_filters = get_filters_metadata(gateway_cls)
    gw_pipes = get_pipes_metadata(gateway_cls)

    event_handlers: dict[str, tuple[str, Callable[..., Any]]] = {}
    for attr_name in dir(gateway_cls):
        if attr_name.startswith("__"):
            continue
        raw_attr = getattr(gateway_cls, attr_name)
        if not callable(raw_attr):
            continue
        ev_name: str | None = getattr(raw_attr, WS_SUBSCRIBE_METADATA_KEY, None)
        if ev_name is not None:
            event_handlers[ev_name] = (attr_name, raw_attr)

    g_guards = tuple(global_guards)
    g_interceptors = tuple(global_interceptors)
    g_filters = tuple(global_filters)
    g_pipes = tuple(global_pipes)

    async def ws_endpoint(websocket: WebSocket) -> None:
        req_cache = RequestContext.get_request_cache() or {}
        connect_ctx = ExecutionContext(
            request=None,
            handler=gateway_cls,
            controller_cls=gateway_cls,
            context_type=ContextType.WS.value,
            websocket=websocket,
        )

        # 1. Connection-level guards
        try:
            for guard_spec in (*g_guards, *gw_guards):
                guard = await _resolve_component(guard_spec, container, module_ref, req_cache)
                allowed = await _maybe_await(guard.can_activate(connect_ctx))
                if not allowed:
                    raise ForbiddenException("Forbidden WebSocket connection")
        except (UnauthorizedException, ForbiddenException, HttpException):
            await websocket.close(code=1008)
            return

        await websocket.accept()

        gw_instance = (
            await container.aresolve(gateway_cls, module_ref, request_cache=req_cache)
            if gateway_cls in module_ref.visible_providers
            else await container.ainstantiate_class(
                gateway_cls, module_ref, request_cache=req_cache
            )
        )

        if isinstance(gw_instance, OnGatewayConnection):
            await _maybe_await(gw_instance.handle_connection(websocket))

        try:
            while True:
                raw_msg = await websocket.receive_json()
                if not isinstance(raw_msg, dict) or "event" not in raw_msg:
                    await websocket.send_json(
                        {"event": "error", "data": {"message": "Frame must include 'event' key"}}
                    )
                    continue

                ev_name = str(raw_msg["event"])
                ev_data = raw_msg.get("data")
                entry = event_handlers.get(ev_name)
                if entry is None:
                    await websocket.send_json(
                        {"event": "error", "data": {"message": f"Unknown event '{ev_name}'"}}
                    )
                    continue

                attr_name, raw_method = entry
                msg_ctx = ExecutionContext(
                    request=None,
                    handler=raw_method,
                    controller_cls=gateway_cls,
                    context_type=ContextType.WS.value,
                    websocket=websocket,
                    data=ev_data,
                )

                method_guards = get_guards_metadata(raw_method)
                method_interceptors = get_interceptors_metadata(raw_method)
                method_filters = get_filters_metadata(raw_method)
                method_pipes = get_pipes_metadata(raw_method)

                all_filters = (*method_filters, *gw_filters, *g_filters)
                all_pipes = (*g_pipes, *gw_pipes, *method_pipes)
                all_interceptors = (*g_interceptors, *gw_interceptors, *method_interceptors)

                try:
                    for guard_spec in method_guards:
                        guard = await _resolve_component(
                            guard_spec, container, module_ref, req_cache
                        )
                        allowed = await _maybe_await(guard.can_activate(msg_ctx))
                        if not allowed:
                            raise ForbiddenException("Forbidden WebSocket event")

                    bound = getattr(gw_instance, attr_name)
                    sig = inspect.signature(raw_method)
                    hints = _resolve_hints_with_extras(raw_method, gateway_cls, module_ref)

                    async def invoke_ws_handler(
                        _bound: Callable[..., Any] = bound,
                        _sig: inspect.Signature = sig,
                        _hints: dict[str, Any] = hints,
                        _data: Any = ev_data,
                        _pipes: tuple[Any, ...] = all_pipes,
                    ) -> Any:
                        call_kwargs: dict[str, Any] = {}
                        for p_name, p in _sig.parameters.items():
                            if p_name == "self":
                                continue
                            ann = _hints.get(p_name, p.annotation)
                            if ann is WebSocket or (
                                isinstance(ann, type) and issubclass(ann, WebSocket)
                            ):
                                call_kwargs[p_name] = websocket
                            else:
                                val = _data
                                if isinstance(ann, type) and issubclass(ann, BaseModel):
                                    val = ann.model_validate(val)
                                if _pipes:
                                    meta = ArgumentMetadata(
                                        type="body",
                                        metatype=ann if isinstance(ann, type) else None,
                                        data=p_name,
                                    )
                                    for p_spec in _pipes:
                                        pipe = await _resolve_component(
                                            p_spec, container, module_ref, req_cache
                                        )
                                        val = await _maybe_await(pipe.transform(val, meta))
                                call_kwargs[p_name] = val
                        return await _maybe_await(_bound(**call_kwargs))

                    next_handler: CallHandler = _FunctionCallHandler(invoke_ws_handler)
                    for ic_spec in reversed(all_interceptors):
                        ic = await _resolve_component(ic_spec, container, module_ref, req_cache)
                        curr_next = next_handler

                        async def _call_ic(
                            _ic: Interceptor = ic,
                            _nh: CallHandler = curr_next,
                            _ctx: ExecutionContext = msg_ctx,
                        ) -> Any:
                            return await _maybe_await(_ic.intercept(_ctx, _nh))

                        next_handler = _FunctionCallHandler(_call_ic)

                    reply = await next_handler.handle()
                    if reply is not None:
                        if isinstance(reply, BaseModel):
                            reply = reply.model_dump(mode="json", by_alias=True)
                        await websocket.send_json({"event": ev_name, "data": reply})

                except Exception as exc:
                    handled = False
                    for f_spec in all_filters:
                        flt = await _resolve_component(f_spec, container, module_ref, req_cache)
                        if isinstance(exc, get_catch_metadata(type(flt))):
                            out = await _maybe_await(flt.catch(exc, msg_ctx))
                            await websocket.send_json({"event": "error", "data": out})
                            handled = True
                            break
                    if not handled:
                        await websocket.send_json({"event": "error", "data": {"message": str(exc)}})
        except WebSocketDisconnect:
            pass
        finally:
            if isinstance(gw_instance, OnGatewayDisconnect):
                await _maybe_await(gw_instance.handle_disconnect(websocket))

    fastapi_app.add_api_websocket_route(gw_meta.path, ws_endpoint, name=gateway_cls.__name__)

    guard_names = tuple(
        g.__name__ if isinstance(g, type) else type(g).__name__ for g in (*g_guards, *gw_guards)
    )
    return RegisteredRouteInfo(
        protocol="WS",
        methods=("WS",),
        path=gw_meta.path,
        controller=gateway_cls.__name__,
        handler=",".join(sorted(event_handlers)) or "*",
        module=module_ref.name,
        guards=guard_names,
        tags=("WebSocket",),
        is_public=False,
    )
