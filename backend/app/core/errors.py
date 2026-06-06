"""Application error types and FastAPI exception handlers."""

import json
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.errors import ErrorBody, ErrorEnvelope


class AppError(Exception):
    """Domain error with stable machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}
        super().__init__(message)


def _correlation_id(request: Request) -> UUID:
    return getattr(request.state, "correlation_id", None) or UUID(int=0)


def _error_response(
    request: Request,
    code: str,
    message: str,
    http_status: int,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    body = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=message,
            details=details or {},
            correlation_id=_correlation_id(request),
        )
    )
    return JSONResponse(status_code=http_status, content=body.model_dump(mode="json"))


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return _error_response(
        request, exc.code, exc.message, exc.http_status, exc.details
    )


async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    return _error_response(
        request,
        code="http.error",
        message=str(exc.detail),
        http_status=exc.status_code,
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return _error_response(
        request,
        code="validation.error",
        message="Request validation failed.",
        http_status=422,
        details={"errors": _json_safe(exc.errors())},
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
