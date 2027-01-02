"""Application error types and global exception handlers.

Defines a single base :class:`AppError` (plus a focused set of HTTP-mapped
subclasses) and registers process-wide exception handlers on the FastAPI app, so
every error — expected or not — returns a consistent JSON envelope and is logged
with structured context.

Per the v8 code-style rules (master context Section 13): known exceptions are
caught explicitly and raised as :class:`AppError` subclasses; unknown exceptions
propagate to the catch-all handler here, which logs them and returns a safe 500
without leaking internals.
"""

from __future__ import annotations

from typing import Any

import asyncpg
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger
from app.schemas.common import ErrorResponse

log = get_logger(__name__)

# From PostgreSQL itself, and from asyncpg before it asks.
_NOT_A_VALUE = (asyncpg.DataError, asyncpg.exceptions._base.DataError)


class AppError(Exception):
    """Base class for all expected, handled application errors.

    Attributes:
        status_code: HTTP status code to return.
        error_code: Stable machine-readable identifier (snake_case), e.g. "not_found".
        message: Human-readable explanation safe to return to clients.
        details: Optional structured context (field errors, identifiers, etc.).
    """

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        error_code: str | None = None,
        status_code: int | None = None,
    ) -> None:
        self.message = message
        self.details = details
        if error_code is not None:
            self.error_code = error_code
        if status_code is not None:
            self.status_code = status_code
        super().__init__(message)


class BadRequestError(AppError):
    """The request was malformed or semantically invalid (HTTP 400)."""

    status_code = status.HTTP_400_BAD_REQUEST
    error_code = "bad_request"


class UnauthorizedError(AppError):
    """Authentication is missing or invalid (HTTP 401)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "unauthorized"


class ForbiddenError(AppError):
    """Authenticated but not permitted (HTTP 403) — used by RBAC enforcement."""

    status_code = status.HTTP_403_FORBIDDEN
    error_code = "forbidden"


class PhoneNotVerifiedError(ForbiddenError):
    """A citizen account has not verified its mobile number yet (HTTP 403).

    Its own error code, so a client can tell "verify your phone first" apart from
    every other refusal and send the person to the verification screen rather
    than showing a generic permission error.
    """

    error_code = "phone_not_verified"


class EmailNotVerifiedError(ForbiddenError):
    """A resident account has not confirmed its email yet (HTTP 403, v1.12.38).

    Its own code, like ``phone_not_verified``: the app shows "Confirm your
    email" rather than a generic refusal.
    """

    error_code = "email_not_verified"


class ReportingPausedError(ForbiddenError):
    """A resident's reporting is paused or removed after prank reports (HTTP 403,
    v1.12.41; app/services/report_strikes.py).

    Its own code, so the app shows when they can report again, why, and the
    911 button, rather than a generic refusal. ``details`` carries ``removed``,
    ``paused_until`` (ISO 8601, or null) and ``step``.
    """

    error_code = "reporting_paused"


class NotFoundError(AppError):
    """The requested resource does not exist (HTTP 404)."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "not_found"


class ConflictError(AppError):
    """The request conflicts with the current resource state (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "conflict"


class MigrationPendingError(ConflictError):
    """The change needs a database migration not applied yet (HTTP 409, v1.12.43).

    Raised in place of a 500 while the server runs ahead of its migration: that
    one change waits, and everything else keeps working.
    """

    error_code = "migration_pending"

    def __init__(
        self,
        message: str = "The database has not been updated for this yet. "
        "Try again once the update is in.",
    ) -> None:
        super().__init__(message)


class ExternalServiceError(AppError):
    """A required third-party service failed or was unavailable (HTTP 502).

    Used by later-phase integrations (Didit.me, Semaphore, Brevo, FCM, DeepSeek).
    """

    status_code = status.HTTP_502_BAD_GATEWAY
    error_code = "external_service_error"


def _request_id(request: Request) -> str | None:
    """Best-effort extraction of the correlation request id set by middleware."""
    rid = getattr(request.state, "request_id", None)
    return rid if isinstance(rid, str) else None


def error_answer(
    *,
    status_code: int,
    error_code: str,
    message: str,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build a JSONResponse from the standard :class:`ErrorResponse` envelope."""
    payload = ErrorResponse(
        error=error_code,
        message=message,
        details=details,
        request_id=request_id,
    )
    headers = {"X-Request-ID": request_id} if request_id else None
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(payload),
        headers=headers,
    )


def answer_unexpected(request: Request, exc: Exception) -> JSONResponse:
    """What no handler below knows: the traceback goes to the log, and the client
    gets a safe message.

    A question with a value the database can't read, a status that doesn't exist or
    a number past its range, is a 422. Never a change: the app gives up a saved
    report at a 4xx, and tries again at a 5xx.
    """
    if request.method == "GET" and isinstance(exc, _NOT_A_VALUE):
        log.warning("request_value_refused", error=str(exc))
        return error_answer(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            error_code="invalid_value",
            message="One of the values in this request isn't valid.",
            request_id=_request_id(request),
        )
    log.error("unhandled_exception", exc_type=type(exc).__name__, exc_info=exc)
    return error_answer(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code="internal_error",
        message="An unexpected error occurred.",
        request_id=_request_id(request),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all global exception handlers on the FastAPI application."""

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        # 5xx are unexpected server-side; 4xx are client errors.
        if exc.status_code >= 500:
            log.error(
                "app_error",
                error_code=exc.error_code,
                status_code=exc.status_code,
                message=exc.message,
                details=exc.details,
            )
        else:
            log.warning(
                "app_error",
                error_code=exc.error_code,
                status_code=exc.status_code,
                message=exc.message,
                details=exc.details,
            )
        return error_answer(
            status_code=exc.status_code,
            error_code=exc.error_code,
            message=exc.message,
            request_id=_request_id(request),
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        log.warning("request_validation_error", error_count=len(errors))
        return error_answer(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            error_code="validation_error",
            message="Request validation failed.",
            request_id=_request_id(request),
            details={"errors": jsonable_encoder(errors)},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP error."
        log.warning("http_exception", status_code=exc.status_code, detail=detail)
        return error_answer(
            status_code=exc.status_code,
            error_code=f"http_{exc.status_code}",
            message=detail,
            request_id=_request_id(request),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return answer_unexpected(request, exc)