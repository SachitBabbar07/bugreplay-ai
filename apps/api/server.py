"""Loopback-only HTTP boundary for the versioned demo API."""

from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from . import access, experiments, reviews

HOST = "127.0.0.1"
PORT = 8030
ORIGIN = f"http://{HOST}:{PORT}"
MAX_REQUEST_BYTES = 32_768
MESSAGES = {
    "session_required": "Start a new demo session.",
    "origin_denied": "Use the local application origin.",
    "csrf_required": "Send the current session's CSRF token.",
    "not_found": "Resource not found.",
    "invalid_report": "Check the redacted report and ordered answers.",
    "invalid_request": "Check the required request fields and types.",
    "stale_revision": "Load the latest revision before editing.",
    "stale_review": "Review and approve the current plan.",
    "session_active": "Sign out before creating another demo session.",
    "experiment_active": "This project already has an active experiment.",
    "key_conflict": "This request key already identifies another submission.",
    "storage_unavailable": "The local database is unavailable.",
}


def _error(request: Request, status: int, code: str) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "code": code,
                "message": MESSAGES[code],
                "retryable": status == 503,
                "request_id": request.state.request_id,
            }
        },
        status_code=status,
    )


def _check(request: Request) -> JSONResponse | None:
    if request.headers.getlist("host") != [f"{HOST}:{PORT}"]:
        return _error(request, 403, "origin_denied")
    origins = request.headers.getlist("origin")
    if (request.method != "GET" or origins) and origins != [ORIGIN]:
        return _error(request, 403, "origin_denied")
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 6 or "transfer-encoding" in request.headers:
            return _error(request, 411, "invalid_request")
        if int(length) > MAX_REQUEST_BYTES:
            return _error(request, 413, "invalid_request")
        if (
            int(length)
            and request.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            return _error(request, 415, "invalid_request")
    return None


def create_api(engine: Engine) -> FastAPI:
    app = FastAPI(title="BugReplay local demo", version="1", docs_url=None, redoc_url=None)
    app.state.engine = engine

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        request.state.request_id = uuid4().hex
        response = _check(request)
        if response is None:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code = exc.detail if exc.detail in MESSAGES else "not_found"
        return _error(request, exc.status_code, code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return _error(request, 422, "invalid_request")

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request: Request, exc: SQLAlchemyError):
        return _error(request, 503, "storage_unavailable")

    for router in (access.router, reviews.router, experiments.router):
        app.include_router(router, prefix=access.PREFIX)
    return app
