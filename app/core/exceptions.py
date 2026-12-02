"""Domain exceptions and RFC 9457 Problem Details FastAPI handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.telemetry import get_correlation_id


class FinGuardError(Exception):
    """Base domain/application error mapped cleanly to RFC 9457 Problem Details."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_type: str = "https://finguard.example/errors/internal-error"
    title: str = "Internal Server Error"

    def __init__(
        self,
        detail: str,
        *,
        status_code: int | None = None,
        error_type: str | None = None,
        title: str | None = None,
        extras: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code
        if error_type is not None:
            self.error_type = error_type
        if title is not None:
            self.title = title
        self.extras = extras or {}


class ValidationDomainError(FinGuardError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_type = "https://finguard.example/errors/validation-error"
    title = "Validation Error"


class UnauthorizedError(FinGuardError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_type = "https://finguard.example/errors/unauthorized"
    title = "Authentication Required"


class ForbiddenError(FinGuardError):
    status_code = status.HTTP_403_FORBIDDEN
    error_type = "https://finguard.example/errors/forbidden"
    title = "Insufficient Permissions"


class NotFoundError(FinGuardError):
    status_code = status.HTTP_404_NOT_FOUND
    error_type = "https://finguard.example/errors/not-found"
    title = "Resource Not Found"


class ConflictError(FinGuardError):
    status_code = status.HTTP_409_CONFLICT
    error_type = "https://finguard.example/errors/conflict"
    title = "Resource Conflict"


class IdempotencyConflictError(ConflictError):
    error_type = "https://finguard.example/errors/idempotency-conflict"
    title = "Idempotency Key Payload Mismatch"


class MakerCheckerViolationError(ForbiddenError):
    error_type = "https://finguard.example/errors/maker-checker-violation"
    title = "Maker-Checker Approval Violation"


class InvalidStateTransitionError(ConflictError):
    error_type = "https://finguard.example/errors/invalid-state-transition"
    title = "Invalid State Transition"


class RateLimitExceededError(FinGuardError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_type = "https://finguard.example/errors/rate-limit-exceeded"
    title = "Rate Limit Exceeded"


class ServiceUnavailableError(FinGuardError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_type = "https://finguard.example/errors/service-unavailable"
    title = "Service Unavailable"


def problem_response(
    *,
    request: Request,
    status_code: int,
    error_type: str,
    title: str,
    detail: str,
    extras: dict[str, Any] | None = None,
) -> JSONResponse:
    payload: dict[str, Any] = {
        "type": error_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": str(request.url.path),
        "correlation_id": get_correlation_id(),
    }
    if extras:
        payload.update(extras)
    return JSONResponse(
        status_code=status_code,
        content=payload,
        media_type="application/problem+json",
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(FinGuardError)
    async def handle_finguard_error(request: Request, exc: FinGuardError) -> JSONResponse:
        return problem_response(
            request=request,
            status_code=exc.status_code,
            error_type=exc.error_type,
            title=exc.title,
            detail=exc.detail,
            extras=exc.extras,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors = [
            {
                "loc": list(err.get("loc", [])),
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return problem_response(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            error_type="https://finguard.example/errors/request-validation",
            title="Request Validation Failed",
            detail="One or more request fields failed validation.",
            extras={"errors": sanitized_errors},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return problem_response(
            request=request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_type="https://finguard.example/errors/internal-error",
            title="Internal Server Error",
            detail="An unexpected error occurred while processing the request.",
        )
