import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logging import request_id_var
from app.services.exceptions import (
    AccountNotFoundError,
    IdempotencyConflictError,
    InsufficientFundsError,
)

logger = logging.getLogger("banco_ledger.errors")


def _get_request_id(request: Request) -> str:
    state_id = getattr(request.state, "request_id", None)
    if isinstance(state_id, str) and state_id:
        return state_id
    ctx_id = request_id_var.get()
    if ctx_id != "-":
        return ctx_id
    return request.headers.get("X-Request-ID") or "-"


def _error_response(request: Request, status_code: int, code: str, detail: Any) -> JSONResponse:
    req_id = _get_request_id(request)
    return JSONResponse(
        status_code=status_code,
        headers={"X-Request-ID": req_id} if req_id != "-" else None,
        content={
            "code": code,
            "detail": detail,
            "request_id": req_id,
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Map domain, validation, HTTP, and unexpected errors to a uniform leak-free format."""

    @app.exception_handler(AccountNotFoundError)
    async def account_not_found_handler(
        request: Request, exc: AccountNotFoundError
    ) -> JSONResponse:
        return _error_response(request, status.HTTP_404_NOT_FOUND, "account_not_found", str(exc))

    @app.exception_handler(IdempotencyConflictError)
    async def idempotency_conflict_handler(
        request: Request, exc: IdempotencyConflictError
    ) -> JSONResponse:
        return _error_response(request, status.HTTP_409_CONFLICT, "idempotency_conflict", str(exc))

    @app.exception_handler(InsufficientFundsError)
    async def insufficient_funds_handler(
        request: Request, exc: InsufficientFundsError
    ) -> JSONResponse:
        return _error_response(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "insufficient_funds",
            str(exc),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(request, exc.status_code, "http_error", exc.detail)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Strip raw user input from validation errors to avoid echoing sensitive values.
        sanitized = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return _error_response(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            sanitized,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = _get_request_id(request)
        # Log only exception type (not str(exc) or trace) to avoid leaking PII/DB details.
        logger.error(
            "unhandled_exception",
            extra={"exception_type": type(exc).__name__, "request_id": req_id},
        )
        return _error_response(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "Internal server error",
        )
