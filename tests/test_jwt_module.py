"""Tests for JwtService, JwtAuthGuard, and JwtModule.

Covers:
- JwtService.create_access_token raises NestAPIException when PyJWT is absent
- JwtModule.for_root(is_global=True) marks module as global
- JwtModule.for_root(is_global=False) does not mark module as global
- JwtAuthGuard.can_activate raises UnauthorizedException when no Authorization header
- JwtAuthGuard.can_activate stores decoded user in request.state.user on success
"""

from __future__ import annotations

import asyncio
import builtins
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nestapi_framework import NestAPIException, UnauthorizedException, is_global_module
from nestapi_framework.auth import JwtAuthGuard, JwtModule, JwtService
from nestapi_framework.common.interfaces import ExecutionContext

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run(coro: Any) -> Any:
    """Run a coroutine in a fresh event loop (avoids deprecation on get_event_loop)."""
    return asyncio.run(coro)


def _fake_request(headers: dict[str, str]) -> MagicMock:
    """Return a MagicMock that looks enough like a Starlette Request."""
    req = MagicMock()
    req.headers = headers
    req.state = MagicMock()
    return req


# ---------------------------------------------------------------------------
# JwtService — PyJWT-absent guard
# ---------------------------------------------------------------------------


def test_create_access_token_raises_when_pyjwt_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """JwtService.create_access_token must raise NestAPIException with the
    'PyJWT is not installed' message when the jwt package cannot be imported."""
    real_import = builtins.__import__

    def _patched_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "jwt":
            raise ImportError("No module named 'jwt'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _patched_import)
    svc = JwtService(secret="test-secret")
    with pytest.raises(NestAPIException, match="PyJWT is not installed"):
        svc.create_access_token({"sub": "user1"})


def test_create_refresh_token_raises_when_pyjwt_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """JwtService.create_refresh_token must also raise NestAPIException when PyJWT is absent."""
    real_import = builtins.__import__

    def _patched_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "jwt":
            raise ImportError("No module named 'jwt'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _patched_import)
    svc = JwtService(secret="test-secret")
    with pytest.raises(NestAPIException, match="PyJWT is not installed"):
        svc.create_refresh_token({"sub": "user1"})


def test_decode_token_raises_when_pyjwt_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """JwtService.decode_token must also raise NestAPIException when PyJWT is absent."""
    real_import = builtins.__import__

    def _patched_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "jwt":
            raise ImportError("No module named 'jwt'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _patched_import)
    svc = JwtService(secret="test-secret")
    with pytest.raises(NestAPIException, match="PyJWT is not installed"):
        svc.decode_token("some.token.value")


# ---------------------------------------------------------------------------
# JwtModule.for_root() — global flag
# ---------------------------------------------------------------------------


def test_jwt_module_for_root_is_global_true() -> None:
    mod = JwtModule.for_root(secret="s", is_global=True)
    assert is_global_module(mod) is True


def test_jwt_module_for_root_is_global_false() -> None:
    mod = JwtModule.for_root(secret="s", is_global=False)
    assert is_global_module(mod) is False


def test_jwt_module_for_root_is_not_global_by_default() -> None:
    mod = JwtModule.for_root(secret="s")
    assert is_global_module(mod) is False


# ---------------------------------------------------------------------------
# JwtAuthGuard — direct unit tests (no HTTP overhead, no PyJWT required)
# ---------------------------------------------------------------------------


def test_jwt_auth_guard_raises_unauthorized_when_no_header() -> None:
    """JwtAuthGuard must raise UnauthorizedException when Authorization header is missing."""
    mock_jwt_svc = MagicMock(spec=JwtService)
    mock_jwt_svc.decode_token.return_value = {"sub": "user1"}
    guard = JwtAuthGuard(jwt_service=mock_jwt_svc)

    fake_request = _fake_request({})
    ctx = ExecutionContext(
        request=fake_request,
        handler=lambda: None,
        controller_cls=object,
    )

    with pytest.raises(UnauthorizedException):
        _run(guard.can_activate(ctx))


def test_jwt_auth_guard_raises_unauthorized_bearer_prefix_missing() -> None:
    """JwtAuthGuard must raise UnauthorizedException when header lacks 'Bearer ' prefix."""
    mock_jwt_svc = MagicMock(spec=JwtService)
    mock_jwt_svc.decode_token.return_value = {"sub": "user1"}
    guard = JwtAuthGuard(jwt_service=mock_jwt_svc)

    fake_request = _fake_request({"Authorization": "Token abc123"})
    ctx = ExecutionContext(
        request=fake_request,
        handler=lambda: None,
        controller_cls=object,
    )

    with pytest.raises(UnauthorizedException):
        _run(guard.can_activate(ctx))


def test_jwt_auth_guard_stores_user_in_request_state_on_success() -> None:
    """JwtAuthGuard must decode the token and store the payload in request.state.user."""
    decoded_payload = {"sub": "user1", "role": "admin"}
    mock_jwt_svc = MagicMock(spec=JwtService)
    mock_jwt_svc.decode_token.return_value = decoded_payload
    guard = JwtAuthGuard(jwt_service=mock_jwt_svc)

    class _FakeState:
        pass

    fake_state_obj = _FakeState()
    fake_request = MagicMock()
    fake_request.headers = {"Authorization": "Bearer valid.token.here"}
    fake_request.state = fake_state_obj

    ctx = ExecutionContext(
        request=fake_request,
        handler=lambda: None,
        controller_cls=object,
    )

    result = _run(guard.can_activate(ctx))
    assert result is True
    assert fake_state_obj.user == decoded_payload  # type: ignore[attr-defined]
    mock_jwt_svc.decode_token.assert_called_once_with("valid.token.here")


# ---------------------------------------------------------------------------
# JwtAuthGuard — HTTP integration via TestClient (mocked decode_token)
# ---------------------------------------------------------------------------


def test_jwt_auth_guard_success_via_http_endpoint() -> None:
    """JwtAuthGuard integrates correctly in a FastAPI endpoint (mocked decode_token)."""
    decoded_payload = {"sub": "user42"}
    mock_jwt_svc = MagicMock(spec=JwtService)
    mock_jwt_svc.decode_token.return_value = decoded_payload

    fastapi_app = FastAPI()

    @fastapi_app.get("/secure")
    async def secure_route(request: Request) -> dict[str, Any]:
        guard = JwtAuthGuard(jwt_service=mock_jwt_svc)
        ctx = ExecutionContext(
            request=request,
            handler=secure_route,
            controller_cls=object,
        )
        await guard.can_activate(ctx)
        user: dict[str, Any] = request.state.user
        return {"user": user}

    client = TestClient(fastapi_app)
    resp = client.get("/secure", headers={"Authorization": "Bearer my.test.token"})
    assert resp.status_code == 200
    assert resp.json() == {"user": {"sub": "user42"}}
    mock_jwt_svc.decode_token.assert_called_once_with("my.test.token")
