"""Structured API errors: one JSON shape for every failure the client can handle."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.audit.store import StoreError
from app.services.bootstrap import ParamsNotFoundError
from app.services.decisions import (
    ApplicationConflictError,
    ApplicationNotFoundError,
    TraceNotFoundError,
)
from app.services.experiment import ResultFileError
from app.services.learning import HeldOutCohortError, NothingToLearnError, RecordConflictError


class ErrorBody(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    error: ErrorBody


class ApiError(Exception):
    """Raised inside a route or service to produce a structured HTTP error."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return _json(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return _json(400, "validation_error", "Request validation failed", {"errors": exc.errors()})

    @app.exception_handler(ApplicationNotFoundError)
    async def _app_missing(_request: Request, exc: ApplicationNotFoundError) -> JSONResponse:
        return _json(404, "application_not_found", str(exc))

    @app.exception_handler(TraceNotFoundError)
    async def _trace_missing(_request: Request, exc: TraceNotFoundError) -> JSONResponse:
        return _json(404, "trace_not_found", str(exc))

    @app.exception_handler(ParamsNotFoundError)
    async def _params_missing(_request: Request, exc: ParamsNotFoundError) -> JSONResponse:
        return _json(404, "params_not_found", str(exc))

    @app.exception_handler(ResultFileError)
    async def _result_missing(_request: Request, exc: ResultFileError) -> JSONResponse:
        return _json(404, "experiment_not_run", str(exc))

    @app.exception_handler(FileNotFoundError)
    async def _file_missing(_request: Request, exc: FileNotFoundError) -> JSONResponse:
        message = str(exc)
        code = (
            "experiment_not_run"
            if "experiment" in message.lower() or "results" in message.lower()
            else "not_found"
        )
        return _json(404, code, message)

    @app.exception_handler(ApplicationConflictError)
    async def _app_conflict(_request: Request, exc: ApplicationConflictError) -> JSONResponse:
        return _json(409, "application_conflict", str(exc))

    @app.exception_handler(RecordConflictError)
    async def _record_conflict(_request: Request, exc: RecordConflictError) -> JSONResponse:
        return _json(409, "record_conflict", str(exc))

    @app.exception_handler(NothingToLearnError)
    async def _nothing_to_learn(_request: Request, exc: NothingToLearnError) -> JSONResponse:
        return _json(409, "nothing_to_learn", str(exc))

    @app.exception_handler(HeldOutCohortError)
    async def _held_out(_request: Request, exc: HeldOutCohortError) -> JSONResponse:
        return _json(409, "held_out_cohort", str(exc))

    @app.exception_handler(StoreError)
    async def _store(_request: Request, exc: StoreError) -> JSONResponse:
        return _json(500, "store_error", str(exc))

    @app.exception_handler(ValueError)
    async def _value(_request: Request, exc: ValueError) -> JSONResponse:
        return _json(400, "bad_request", str(exc))

    @app.exception_handler(LookupError)
    async def _lookup(_request: Request, exc: LookupError) -> JSONResponse:
        return _json(404, "not_found", str(exc))


def _json(
    status: int, code: str, message: str, details: dict[str, Any] | None = None
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details or {}))
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))
