from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import NestAPIException, UnauthorizedException
from nestapi_framework.common.interfaces import CanActivate, ExecutionContext, ValueProvider
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.module import Global, Module

_PYJWT_MISSING_MSG = "PyJWT is not installed. Run: pip install PyJWT"


def _import_jwt() -> Any:
    """Return the ``jwt`` module or raise ``NestAPIException`` if it is not installed."""
    try:
        import jwt  # type: ignore[import-not-found]

        return jwt
    except ImportError as exc:
        raise NestAPIException(_PYJWT_MISSING_MSG) from exc


@Injectable(scope=Scope.SINGLETON)
class JwtService:
    """Lightweight JWT service for creating and validating tokens."""

    def __init__(
        self,
        secret: str,
        algorithm: str = "HS256",
        access_expire_minutes: int = 30,
        refresh_expire_days: int = 7,
    ) -> None:
        self._secret = secret
        self._algorithm = algorithm
        self._access_expire_minutes = access_expire_minutes
        self._refresh_expire_days = refresh_expire_days

    def create_access_token(self, payload: dict[str, Any]) -> str:
        """Return a signed JWT with an ``exp`` claim set to *access_expire_minutes* from now."""
        jwt = _import_jwt()
        data = dict(payload)
        data["exp"] = datetime.now(tz=UTC) + timedelta(minutes=self._access_expire_minutes)
        result: str = jwt.encode(data, self._secret, algorithm=self._algorithm)
        return result

    def create_refresh_token(self, payload: dict[str, Any]) -> str:
        """Return a signed JWT with an ``exp`` claim set to *refresh_expire_days* from now."""
        jwt = _import_jwt()
        data = dict(payload)
        data["exp"] = datetime.now(tz=UTC) + timedelta(days=self._refresh_expire_days)
        result: str = jwt.encode(data, self._secret, algorithm=self._algorithm)
        return result

    def decode_token(self, token: str) -> dict[str, Any]:
        """Decode and validate *token*; raises ``UnauthorizedException`` on any failure."""
        jwt = _import_jwt()
        try:
            payload: dict[str, Any] = jwt.decode(token, self._secret, algorithms=[self._algorithm])
            return payload
        except Exception as exc:
            raise UnauthorizedException("Invalid or expired token") from exc


@Injectable()
class JwtAuthGuard(CanActivate):
    """Guard that validates a Bearer JWT from the ``Authorization`` header."""

    def __init__(self, jwt_service: JwtService) -> None:
        self._jwt_service = jwt_service

    async def can_activate(self, context: ExecutionContext) -> bool:
        """Extract the Bearer token, validate it, and store the payload in ``request.state.user``.

        Raises:
            UnauthorizedException: When the header is missing, malformed, or the token is invalid.
        """
        request = context.get_request()
        auth_header: str | None = request.headers.get("Authorization")

        if not auth_header or not auth_header.startswith("Bearer "):
            raise UnauthorizedException("Missing or malformed Authorization header")

        token = auth_header[len("Bearer ") :]
        payload = self._jwt_service.decode_token(token)
        request.state.user = payload
        return True


class JwtModule:
    """Dynamic module factory that provides and exports ``JwtService`` and ``JwtAuthGuard``."""

    @classmethod
    def for_root(
        cls,
        secret: str,
        algorithm: str = "HS256",
        access_expire_minutes: int = 30,
        refresh_expire_days: int = 7,
        is_global: bool = False,
    ) -> type[Any]:
        """Return a configured ``@Module`` exporting ``JwtService`` and providing ``JwtAuthGuard``.

        Args:
            secret: The HMAC secret (or RSA/EC key) used to sign tokens.
            algorithm: JWT signing algorithm, e.g. ``"HS256"`` or ``"RS256"``.
            access_expire_minutes: Lifetime for access tokens in minutes.
            refresh_expire_days: Lifetime for refresh tokens in days.
            is_global: When ``True``, apply ``@Global()`` so ``JwtService`` is resolvable
                application-wide without each feature module importing ``JwtModule``.
        """
        jwt_config = ValueProvider(
            provide="_JwtServiceArgs",
            use_value={
                "secret": secret,
                "algorithm": algorithm,
                "access_expire_minutes": access_expire_minutes,
                "refresh_expire_days": refresh_expire_days,
            },
        )

        from nestapi_framework.common.interfaces import FactoryProvider

        jwt_service_provider = FactoryProvider(
            provide=JwtService,
            use_factory=lambda cfg: JwtService(
                secret=cfg["secret"],
                algorithm=cfg["algorithm"],
                access_expire_minutes=cfg["access_expire_minutes"],
                refresh_expire_days=cfg["refresh_expire_days"],
            ),
            inject=["_JwtServiceArgs"],
            scope=Scope.SINGLETON,
        )

        @Module(
            providers=[
                jwt_config,
                jwt_service_provider,
                JwtAuthGuard,
            ],
            exports=[JwtService],
        )
        class _JwtDynamicModule:
            pass

        _JwtDynamicModule.__name__ = "JwtDynamicModule"

        if is_global:
            Global()(_JwtDynamicModule)

        return _JwtDynamicModule
