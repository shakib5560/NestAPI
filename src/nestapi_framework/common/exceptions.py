from __future__ import annotations

from typing import Any


class NestAPIException(Exception):
    """Base exception for framework-level errors."""


class CircularDependencyException(NestAPIException):
    """Raised when a circular dependency is detected in modules or providers."""

    def __init__(self, cycle: list[str], kind: str = "dependency") -> None:
        self.cycle = cycle
        path = " -> ".join(cycle)
        hint = (
            " How to fix: extract shared logic into a dedicated service/module, "
            "or decouple cross-domain calls with EventBus / @OnEvent."
        )
        super().__init__(f"Circular {kind} detected: {path}.{hint}")


class ProviderNotFoundException(NestAPIException):
    """Raised when a requested provider token cannot be resolved in the module scope."""

    def __init__(
        self,
        token: Any,
        module_name: str | None = None,
        *,
        consumer_name: str | None = None,
    ) -> None:
        self.token = token
        self.module_name = module_name
        self.consumer_name = consumer_name
        token_name = getattr(token, "__name__", repr(token))
        target_ctx = f" (required by '{consumer_name}')" if consumer_name else ""
        if module_name:
            msg = (
                f"NestAPI cannot resolve dependency '{token_name}'{target_ctx} "
                f"in module '{module_name}'. "
                f"Ensure it is registered in '{module_name}' providers, "
                "exported by an imported module, or marked @Global(). "
                "For string/symbol tokens, annotate with Annotated[T, Inject('TOKEN')]."
            )
        else:
            msg = (
                f"NestAPI cannot resolve dependency '{token_name}'{target_ctx}. "
                "How to fix: register the provider in your @Module/@App providers list."
            )
        super().__init__(msg)


class ScopeViolationException(NestAPIException):
    """Raised when a singleton captures a request-scoped dependency in strict mode,
    or when a request-scoped provider is resolved outside an active request context.
    """

    def __init__(self, message: str, *, chain: list[str] | None = None) -> None:
        self.chain = chain or []
        super().__init__(message)


class ConfigValidationException(NestAPIException):
    """Raised when typed configuration schema validation fails at application startup."""

    def __init__(self, schema_name: str, errors: list[str]) -> None:
        self.schema_name = schema_name
        self.errors = errors
        formatted = "; ".join(errors)
        super().__init__(
            f"Configuration validation failed for '{schema_name}': {formatted}. "
            "How to fix: check your .env file and required environment variables."
        )


class HttpException(Exception):
    """Base HTTP exception mapped to structured JSON error responses."""

    def __init__(
        self,
        status_code: int,
        detail: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.detail = detail if detail is not None else self._default_detail()
        self.headers = headers
        super().__init__(str(self.detail))

    def _default_detail(self) -> str:
        return "HTTP Error"

    def to_dict(self) -> dict[str, Any]:
        """Serialize exception payload for JSON responses."""
        if isinstance(self.detail, dict):
            return {"statusCode": self.status_code, **self.detail}
        return {"statusCode": self.status_code, "message": self.detail}


class BadRequestException(HttpException):
    """400 Bad Request."""

    def __init__(self, detail: Any = "Bad Request", headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=400, detail=detail, headers=headers)


class UnauthorizedException(HttpException):
    """401 Unauthorized."""

    def __init__(self, detail: Any = "Unauthorized", headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=401, detail=detail, headers=headers)


class ForbiddenException(HttpException):
    """403 Forbidden."""

    def __init__(self, detail: Any = "Forbidden", headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=403, detail=detail, headers=headers)


class NotFoundException(HttpException):
    """404 Not Found."""

    def __init__(self, detail: Any = "Not Found", headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=404, detail=detail, headers=headers)


class ConflictException(HttpException):
    """409 Conflict."""

    def __init__(self, detail: Any = "Conflict", headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=409, detail=detail, headers=headers)


class PayloadTooLargeException(HttpException):
    """413 Payload Too Large."""

    def __init__(
        self, detail: Any = "Payload Too Large", headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status_code=413, detail=detail, headers=headers)


class UnprocessableEntityException(HttpException):
    """422 Unprocessable Entity."""

    def __init__(
        self, detail: Any = "Unprocessable Entity", headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status_code=422, detail=detail, headers=headers)


class TooManyRequestsException(HttpException):
    """429 Too Many Requests."""

    def __init__(
        self,
        detail: Any = "Too Many Requests",
        *,
        retry_after: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        merged_headers = dict(headers) if headers else {}
        if retry_after is not None:
            merged_headers["Retry-After"] = str(retry_after)
        super().__init__(
            status_code=429,
            detail=detail,
            headers=merged_headers or None,
        )


class InternalServerErrorException(HttpException):
    """500 Internal Server Error."""

    def __init__(
        self, detail: Any = "Internal Server Error", headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status_code=500, detail=detail, headers=headers)


class ServiceUnavailableException(HttpException):
    """503 Service Unavailable."""

    def __init__(
        self, detail: Any = "Service Unavailable", headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status_code=503, detail=detail, headers=headers)


class GatewayTimeoutException(HttpException):
    """504 Gateway Timeout."""

    def __init__(
        self, detail: Any = "Gateway Timeout", headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status_code=504, detail=detail, headers=headers)


class NPlusOneDetectedException(NestAPIException):
    """Raised in strict profiler mode when N+1 or excessive database queries are detected."""

    def __init__(
        self,
        total_queries: int,
        duplicates: dict[str, int],
    ) -> None:
        self.total_queries = total_queries
        self.duplicates = duplicates
        dup_summary = ", ".join(f"{k} (x{v})" for k, v in duplicates.items())
        super().__init__(
            f"N+1 / excessive query pattern detected: {total_queries} total queries; "
            f"duplicates: [{dup_summary}]. "
            "How to fix: batch queries with BaseDataLoader or eager-load relations via include={}."
        )
