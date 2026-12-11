"""Tests for NestAPI v3.0 Milestone 3: Hardened Auth, RBAC/ABAC, OpenAPI Security, & Params."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import types
from datetime import datetime
from typing import Annotated, Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from nestapi_framework import (
    AppFactory,
    Controller,
    ExecutionContext,
    Get,
    JwtAuthGuard,
    JwtModule,
    JwtService,
    Module,
    Public,
    RequestContext,
    Roles,
    UnauthorizedException,
    UseGuards,
)
from nestapi_framework.auth import (
    ApiKeyAuthGuard,
    PasswordService,
    PermissionsGuard,
    PoliciesGuard,
    RolesGuard,
)
from nestapi_framework.decorators import (
    CheckPolicies,
    ClientIp,
    CurrentTenant,
    CurrentUser,
    CurrentUserAs,
    Permissions,
    RequestId,
    create_param_decorator,
)


def _install_minimal_hs256_jwt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide an RFC-7519 HS256 `jwt` stub in `sys.modules` when PyJWT is not installed."""
    fake_jwt = types.ModuleType("jwt")

    def _b64url_enc(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    def _b64url_dec(s: str) -> bytes:
        pad = "=" * (-len(s) % 4)
        return base64.urlsafe_b64decode(s + pad)

    def encode(payload: dict[str, Any], key: str, algorithm: str = "HS256") -> str:
        assert algorithm == "HS256"
        norm: dict[str, Any] = {}
        for k, v in payload.items():
            norm[k] = int(v.timestamp()) if isinstance(v, datetime) else v
        hdr = _b64url_enc(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        bdy = _b64url_enc(json.dumps(norm).encode())
        sig = _b64url_enc(hmac.new(key.encode(), f"{hdr}.{bdy}".encode(), hashlib.sha256).digest())
        return f"{hdr}.{bdy}.{sig}"

    def decode(
        token: str,
        key: str,
        algorithms: list[str] | None = None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        assert algorithms and "HS256" in algorithms
        hdr, bdy, sig = token.split(".")
        expected_sig = _b64url_enc(
            hmac.new(key.encode(), f"{hdr}.{bdy}".encode(), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid signature")
        data: dict[str, Any] = json.loads(_b64url_dec(bdy))
        if "exp" in data and data["exp"] < datetime.now().timestamp():
            raise ValueError("Expired token")
        return data

    fake_jwt.encode = encode  # type: ignore[attr-defined]
    fake_jwt.decode = decode  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "jwt", fake_jwt)


def test_jwt_token_confusion_prevention_rotation_and_revocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_minimal_hs256_jwt(monkeypatch)
    svc = JwtService(secret="top-secret-key")

    pair = svc.create_token_pair({"sub": "u-100", "role": "admin"})
    access = pair["access_token"]
    refresh = pair["refresh_token"]

    # Access token decodes cleanly as access
    decoded_acc = svc.decode_token(access)
    assert decoded_acc["sub"] == "u-100"
    assert decoded_acc["typ"] == "access"
    assert "jti" in decoded_acc

    # Refresh token MUST be rejected when presented as an access token!
    with pytest.raises(UnauthorizedException, match="Invalid token type 'refresh'"):
        svc.decode_token(refresh)

    # Refresh rotation revokes old refresh token JTI and issues a fresh pair
    new_pair = svc.rotate_refresh_token(refresh)
    with pytest.raises(UnauthorizedException, match="revoked"):
        svc.decode_refresh_token(refresh)

    assert svc.decode_token(new_pair["access_token"])["sub"] == "u-100"

    # Direct access token revocation
    svc.revoke_token(access)
    with pytest.raises(UnauthorizedException, match="revoked"):
        svc.decode_token(access)


def test_password_service_scrypt_hashing_and_constant_time_verify() -> None:
    pwd = PasswordService(n=1024, r=8, p=1)  # fast N for unit test
    hashed = pwd.hash_password("SuperSecret!2026")
    assert hashed.startswith("$scrypt$")
    assert pwd.verify_password("SuperSecret!2026", hashed) is True
    assert pwd.verify_password("WrongPassword", hashed) is False
    assert pwd.needs_rehash(hashed) is False


def test_rbac_abac_guards_openapi_security_and_param_decorators(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_minimal_hs256_jwt(monkeypatch)

    class UserPrincipal(BaseModel):
        sub: str
        role: str
        permissions: list[str] = []

    AcceptLang = create_param_decorator(
        lambda ctx: ctx.get_request().headers.get("Accept-Language", "en")
    )

    def can_manage_tenant(user: Any, ctx: ExecutionContext) -> bool:
        return bool(user and user.get("tenant") == ctx.get_request().headers.get("X-Tenant-ID"))

    @Controller("/vault", tags=["Vault"])
    @UseGuards(JwtAuthGuard, RolesGuard, PermissionsGuard, PoliciesGuard)
    class VaultController:
        @Get("/health")
        @Public()
        async def public_health(self, lang: AcceptLang) -> dict[str, str]:
            return {"status": "open", "lang": lang}

        @Get("/me")
        async def me(
            self,
            user: CurrentUser,
            typed_user: Annotated[UserPrincipal, CurrentUserAs(UserPrincipal)],
            tenant: CurrentTenant,
            req_id: RequestId,
            ip: ClientIp,
        ) -> dict[str, Any]:
            return {
                "sub": typed_user.sub,
                "ctx_matches": user == RequestContext.get_user(),
                "tenant": tenant,
                "req_id": req_id,
                "ip": ip,
            }

        @Get("/nuke")
        @Roles("superadmin")
        @Permissions("vault:destroy")
        @CheckPolicies(can_manage_tenant)
        async def nuke(self) -> dict[str, bool]:
            return {"destroyed": True}

    @Controller("/webhook")
    @UseGuards(ApiKeyAuthGuard("wh_secret_123"))
    class WebhookController:
        @Get("/ping")
        async def ping(self) -> dict[str, bool]:
            return {"webhook": True}

    @Module(
        imports=[JwtModule.for_root(secret="vault-secret", is_global=True)],
        controllers=[VaultController, WebhookController],
        providers=[RolesGuard, PermissionsGuard, PoliciesGuard],
    )
    class SecurityAppModule:
        pass

    app = AppFactory.create(SecurityAppModule)
    jwt_svc = app.resolve(JwtService)

    with TestClient(app.get_fastapi_instance()) as client:
        # 1. OpenAPI schema has BOTH BearerAuth and ApiKeyAuth securitySchemes wired automatically!
        openapi = client.get("/openapi.json").json()
        schemes = openapi["components"]["securitySchemes"]
        assert "BearerAuth" in schemes
        assert "ApiKeyAuth" in schemes
        # Public route has no security requirement; protected route requires BearerAuth
        assert "security" not in openapi["paths"]["/vault/health"]["get"]
        assert openapi["paths"]["/vault/me"]["get"]["security"] == [{"BearerAuth": []}]

        # 2. @Public() route bypasses JwtAuthGuard and custom param decorator works
        r_pub = client.get("/vault/health", headers={"Accept-Language": "bn-BD"})
        assert r_pub.status_code == 200
        assert r_pub.json() == {"status": "open", "lang": "bn-BD"}

        # 3. Protected route with param decorators
        member_tok = jwt_svc.create_access_token(
            {"sub": "u-1", "role": "member", "permissions": [], "tenant": "acme"}
        )
        r_me = client.get(
            "/vault/me",
            headers={
                "Authorization": f"Bearer {member_tok}",
                "X-Tenant-ID": "acme",
                "X-Request-ID": "req-777",
                "X-Forwarded-For": "203.0.113.9, 10.0.0.1",
            },
        )
        assert r_me.status_code == 200
        assert r_me.json() == {
            "sub": "u-1",
            "ctx_matches": True,
            "tenant": "acme",
            "req_id": "req-777",
            "ip": "203.0.113.9",
        }

        # 4. RBAC denies member on /vault/nuke (403)
        r_denied = client.get(
            "/vault/nuke",
            headers={"Authorization": f"Bearer {member_tok}", "X-Tenant-ID": "acme"},
        )
        assert r_denied.status_code == 403

        # 5. Superadmin with permission + matching tenant ABAC policy succeeds
        admin_tok = jwt_svc.create_access_token(
            {
                "sub": "u-root",
                "role": "superadmin",
                "permissions": ["vault:destroy"],
                "tenant": "acme",
            }
        )
        r_ok = client.get(
            "/vault/nuke",
            headers={"Authorization": f"Bearer {admin_tok}", "X-Tenant-ID": "acme"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json() == {"destroyed": True}

        # 6. ABAC policy blocks when tenant mismatches
        r_bad_tenant = client.get(
            "/vault/nuke",
            headers={"Authorization": f"Bearer {admin_tok}", "X-Tenant-ID": "other-org"},
        )
        assert r_bad_tenant.status_code == 403

        # 7. ApiKeyAuthGuard
        assert client.get("/webhook/ping").status_code == 401
        assert (
            client.get("/webhook/ping", headers={"X-API-Key": "wh_secret_123"}).status_code == 200
        )
