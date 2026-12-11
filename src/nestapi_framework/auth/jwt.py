from __future__ import annotations

import inspect
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from nestapi_framework.auth.password import PasswordService
from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import NestAPIException, UnauthorizedException
from nestapi_framework.common.interfaces import (
    CanActivate,
    ExecutionContext,
    FactoryProvider,
    ValueProvider,
)
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import is_public
from nestapi_framework.decorators.module import Global, Module

_PYJWT_MISSING_MSG = "PyJWT is not installed. Run: pip install PyJWT"


class TokenBlacklist(Protocol):
    """Protocol for revoked JWT `jti` tracking."""

    def revoke(self, jti: str, expires_at: float | None = None) -> None: ...

    def is_revoked(self, jti: str) -> bool: ...


class InMemoryTokenBlacklist:
    """Zero-dependency TTL-pruned in-memory token revocation list."""

    def __init__(self) -> None:
        self._revoked: dict[str, float] = {}

    def revoke(self, jti: str, expires_at: float | None = None) -> None:
        now = time.time()
        self._prune(now)
        self._revoked[jti] = expires_at if expires_at is not None else (now + 86400 * 30)

    def is_revoked(self, jti: str) -> bool:
        exp = self._revoked.get(jti)
        if exp is None:
            return False
        if exp < time.time():
            self._revoked.pop(jti, None)
            return False
        return True

    def _prune(self, now: float) -> None:
        if len(self._revoked) > 1024:
            expired = [k for k, v in self._revoked.items() if v < now]
            for k in expired:
                self._revoked.pop(k, None)


def _import_jwt() -> Any:
    """Return the ``jwt`` module or raise ``NestAPIException`` if it is not installed."""
    try:
        import jwt  # type: ignore[import-not-found]

        return jwt
    except ImportError as exc:
        raise NestAPIException(_PYJWT_MISSING_MSG) from exc


@Injectable(scope=Scope.SINGLETON)
class JwtService:
    """JWT service with strict Access/Refresh token-type separation and JTI revocation."""

    def __init__(
        self,
        secret: str,
        algorithm: str = "HS256",
        access_expire_minutes: int = 30,
        refresh_expire_days: int = 7,
        *,
        issuer: str | None = None,
        audience: str | None = None,
        blacklist: TokenBlacklist | None = None,
    ) -> None:
        self._secret = secret
        self._algorithm = algorithm
        self._access_expire_minutes = access_expire_minutes
        self._refresh_expire_days = refresh_expire_days
        self._issuer = issuer
        self._audience = audience
        self._blacklist: TokenBlacklist = blacklist or InMemoryTokenBlacklist()

    def create_access_token(self, payload: dict[str, Any]) -> str:
        """Create a signed access JWT (`typ='access'`) with `iat`, `jti`, and `exp` claims."""
        jwt = _import_jwt()
        now = datetime.now(tz=UTC)
        data = dict(payload)
        data.setdefault("typ", "access")
        data.setdefault("iat", now)
        data.setdefault("jti", uuid.uuid4().hex)
        if self._issuer and "iss" not in data:
            data["iss"] = self._issuer
        if self._audience and "aud" not in data:
            data["aud"] = self._audience
        data["exp"] = now + timedelta(minutes=self._access_expire_minutes)
        result: str = jwt.encode(data, self._secret, algorithm=self._algorithm)
        return result

    def create_refresh_token(self, payload: dict[str, Any]) -> str:
        """Create a signed refresh JWT (`typ='refresh'`) with `iat`, `jti`, and `exp` claims."""
        jwt = _import_jwt()
        now = datetime.now(tz=UTC)
        data = dict(payload)
        data["typ"] = "refresh"
        data.setdefault("iat", now)
        data.setdefault("jti", uuid.uuid4().hex)
        if self._issuer and "iss" not in data:
            data["iss"] = self._issuer
        if self._audience and "aud" not in data:
            data["aud"] = self._audience
        data["exp"] = now + timedelta(days=self._refresh_expire_days)
        result: str = jwt.encode(data, self._secret, algorithm=self._algorithm)
        return result

    def create_token_pair(self, payload: dict[str, Any]) -> dict[str, str]:
        """Issue both an `access_token` and `refresh_token` in one call."""
        return {
            "access_token": self.create_access_token(payload),
            "refresh_token": self.create_refresh_token(payload),
            "token_type": "bearer",
        }

    def decode_token(
        self,
        token: str,
        *,
        expected_type: str | None = "access",
    ) -> dict[str, Any]:
        """Decode and validate `token`, preventing refresh-token-as-access-token confusion."""
        jwt = _import_jwt()
        decode_kwargs: dict[str, Any] = {}
        if self._issuer:
            decode_kwargs["issuer"] = self._issuer
        if self._audience:
            decode_kwargs["audience"] = self._audience

        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                **decode_kwargs,
            )
        except Exception as exc:
            raise UnauthorizedException("Invalid or expired token") from exc

        token_typ = payload.get("typ", "access")
        if expected_type is not None and token_typ != expected_type:
            raise UnauthorizedException(
                f"Invalid token type '{token_typ}': expected '{expected_type}' token"
            )

        jti = payload.get("jti")
        if isinstance(jti, str) and self._blacklist.is_revoked(jti):
            raise UnauthorizedException("Token has been revoked")

        return payload

    def decode_refresh_token(self, token: str) -> dict[str, Any]:
        """Decode and validate a refresh token (`typ='refresh'`)."""
        return self.decode_token(token, expected_type="refresh")

    def rotate_refresh_token(self, refresh_token: str) -> dict[str, str]:
        """Validate `refresh_token`, revoke its `jti`, and issue a fresh token pair."""
        payload = self.decode_refresh_token(refresh_token)
        jti = payload.get("jti")
        exp = payload.get("exp")
        if isinstance(jti, str):
            self._blacklist.revoke(jti, float(exp) if isinstance(exp, (int, float)) else None)
        clean_claims = {k: v for k, v in payload.items() if k not in {"typ", "exp", "iat", "jti"}}
        return self.create_token_pair(clean_claims)

    def revoke_token(self, token_or_jti: str) -> None:
        """Revoke either a raw JWT string or a direct `jti` identifier."""
        if "." in token_or_jti:
            payload = self.decode_token(token_or_jti, expected_type=None)
            jti = payload.get("jti")
            exp = payload.get("exp")
            if isinstance(jti, str):
                self._blacklist.revoke(jti, float(exp) if isinstance(exp, (int, float)) else None)
            return
        self._blacklist.revoke(token_or_jti)


@Injectable()
class JwtAuthGuard(CanActivate):
    """Bearer JWT guard supporting `@Public()`, `RequestContext.user`, WS, and Swagger UI auth."""

    openapi_security_name = "BearerAuth"
    openapi_security_scheme = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }

    def __init__(self, jwt_service: JwtService) -> None:
        self._jwt_service = jwt_service

    async def can_activate(self, context: ExecutionContext) -> bool:
        """Validate Bearer JWT unless route/controller is decorated with `@Public()`."""
        if is_public(context.get_handler()) or is_public(context.get_class()):
            return True

        auth_header: str | None = None
        if context.request is not None:
            auth_header = context.request.headers.get("Authorization")
        elif context.websocket is not None:
            auth_header = context.websocket.headers.get("Authorization")
            if not auth_header:
                q_tok = context.websocket.query_params.get("token")
                if q_tok:
                    auth_header = f"Bearer {q_tok}"

        if not auth_header or not auth_header.startswith("Bearer "):
            raise UnauthorizedException("Missing or malformed Authorization header")

        token = auth_header[len("Bearer ") :]
        payload = self._jwt_service.decode_token(token)

        if context.request is not None:
            context.request.state.user = payload
        if context.websocket is not None:
            context.websocket.state.user = payload
        RequestContext.set_user(payload)
        return True


class JwtModule:
    """Dynamic module factory providing `JwtService`, `JwtAuthGuard`, and `PasswordService`."""

    @classmethod
    def for_root(
        cls,
        secret: str,
        algorithm: str = "HS256",
        access_expire_minutes: int = 30,
        refresh_expire_days: int = 7,
        is_global: bool = False,
        *,
        issuer: str | None = None,
        audience: str | None = None,
    ) -> type[Any]:
        """Return a configured `@Module` exporting `JwtService` and auth helpers."""
        jwt_config = ValueProvider(
            provide="_JwtServiceArgs",
            use_value={
                "secret": secret,
                "algorithm": algorithm,
                "access_expire_minutes": access_expire_minutes,
                "refresh_expire_days": refresh_expire_days,
                "issuer": issuer,
                "audience": audience,
            },
        )

        jwt_service_provider = FactoryProvider(
            provide=JwtService,
            use_factory=lambda cfg: JwtService(
                secret=cfg["secret"],
                algorithm=cfg["algorithm"],
                access_expire_minutes=cfg["access_expire_minutes"],
                refresh_expire_days=cfg["refresh_expire_days"],
                issuer=cfg["issuer"],
                audience=cfg["audience"],
            ),
            inject=["_JwtServiceArgs"],
            scope=Scope.SINGLETON,
        )

        @Module(
            providers=[
                jwt_config,
                jwt_service_provider,
                JwtAuthGuard,
                PasswordService,
            ],
            exports=[JwtService, JwtAuthGuard, PasswordService],
        )
        class _JwtDynamicModule:
            pass

        _JwtDynamicModule.__name__ = "JwtDynamicModule"

        if is_global:
            Global()(_JwtDynamicModule)

        return _JwtDynamicModule

    @classmethod
    def for_root_async(
        cls,
        *,
        use_factory: Callable[..., dict[str, Any] | JwtService],
        imports: Sequence[Any] = (),
        inject: Sequence[Any] = (),
        is_global: bool = False,
    ) -> type[Any]:
        """Asynchronously configure `JwtModule` from DI providers (e.g. `ConfigService`)."""

        async def _factory(*deps: Any) -> JwtService:
            raw = use_factory(*deps)
            res = await raw if inspect.isawaitable(raw) else raw
            if isinstance(res, JwtService):
                return res
            return JwtService(**res)

        @Module(
            imports=imports,
            providers=[
                FactoryProvider(
                    provide=JwtService,
                    use_factory=_factory,
                    inject=inject,
                    scope=Scope.SINGLETON,
                ),
                JwtAuthGuard,
                PasswordService,
            ],
            exports=[JwtService, JwtAuthGuard, PasswordService],
        )
        class _JwtAsyncDynamicModule:
            pass

        _JwtAsyncDynamicModule.__name__ = "JwtAsyncDynamicModule"

        if is_global:
            Global()(_JwtAsyncDynamicModule)

        return _JwtAsyncDynamicModule
