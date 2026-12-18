"""
RECOVERX — FastAPI application factory.

Security controls applied here:
- CORSMiddleware with explicit origin allowlist (never wildcard).
- Content-Type enforcement middleware for all mutating requests.
- Startup hook to create required directories and mark interrupted drills as ERROR.
- Consistent JSON error responses for all 4xx/5xx cases.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    audit,
    connectors,
    coverage,
    demo,
    drills,
    health,
    inventory,
    manifests,
    overview,
    reports,
    sources,
)
from app.config import get_settings

logger = logging.getLogger(__name__)

# ── Lifespan (startup/shutdown) ───────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run startup tasks before serving requests."""
    settings = get_settings()
    settings.ensure_dirs()
    _mark_interrupted_drills_as_error()
    yield
    # Shutdown: nothing to clean up for MVP (no connection pools, no queues).


def _mark_interrupted_drills_as_error() -> None:
    """
    At startup, any drill or scan that was PENDING/RUNNING when the process died
    is now stuck. Mark it ERROR so the UI does not show it as perpetually running.

    Errors are silently swallowed here: on a fresh install with no DB yet,
    or in test environments with an in-memory DB, this is a no-op.
    """
    from app.db.session import get_session_factory
    from app.models.orm import Drill, Scan

    session_local = get_session_factory()
    db = session_local()
    now = datetime.now(UTC).isoformat()
    try:
        stuck_drills = db.query(Drill).filter(Drill.status.in_(["PENDING", "RUNNING"])).all()
        for drill in stuck_drills:
            drill.status = "ERROR"
            drill.error_detail = "Interrupted by process restart."
            drill.finished_at = now
        stuck_scans = db.query(Scan).filter(Scan.status.in_(["PENDING", "RUNNING"])).all()
        for scan in stuck_scans:
            scan.status = "ERROR"
            scan.error_detail = "Interrupted by process restart."
            scan.finished_at = now
        if stuck_drills or stuck_scans:
            db.commit()
    except Exception as exc:
        # DB may not exist yet (fresh install) or tables may not be created yet.
        # This is not a fatal error; drills will be corrected on next clean startup.
        logger.debug("Skipping interrupted drill cleanup on startup: %s", type(exc).__name__)
    finally:
        db.close()


# ── Application factory ───────────────────────────────────────────────────────

def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="RECOVERX API",
        version=settings.app_version,
        description="Unified Backup Analysis & Recovery Verification Platform",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # ── CORS middleware ───────────────────────────────────────────────────────
    # Wildcard "*" is rejected by Settings validator at startup.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    # ── Content-Type enforcement middleware ───────────────────────────────────
    # All mutating requests (POST, PATCH, PUT, DELETE with body) must declare
    # Content-Type: application/json.  This prevents CSRF from HTML form posts.
    @app.middleware("http")
    async def enforce_json_content_type(request: Request, call_next):
        mutating_methods = {"POST", "PATCH", "PUT", "DELETE"}
        if request.method in mutating_methods:
            content_type = request.headers.get("content-type", "")
            media_type = content_type.split(";")[0].strip().lower()
            # Allow requests with no body (e.g. POST to trigger scan or DELETE without body)
            # by checking content-length / transfer-encoding.
            has_body = (
                request.headers.get("content-length", "0") != "0"
                or "transfer-encoding" in request.headers
            )
            if has_body and media_type != "application/json":
                return JSONResponse(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    content={
                        "error": "UNSUPPORTED_MEDIA_TYPE",
                        "detail": "Content-Type must be application/json for mutating requests.",
                        "status_code": 415,
                    },
                )
        return await call_next(request)

    # ── Global exception handlers ─────────────────────────────────────────────
    from fastapi import HTTPException as FastAPIHTTPException
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(FastAPIHTTPException)
    async def http_exception_handler(request: Request, exc: FastAPIHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": "HTTP_ERROR",
                "detail": exc.detail,
                "status_code": exc.status_code,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        # exc.errors() may contain non-JSON-serializable objects in Pydantic v2.
        # Coerce each error to a simple dict with only string values.
        safe_errors = [
            {
                "type": str(e.get("type", "")),
                "loc": [str(loc) for loc in e.get("loc", [])],
                "msg": str(e.get("msg", "")),
            }
            for e in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": "VALIDATION_ERROR",
                "detail": safe_errors,
                "status_code": 422,
            },
        )

    # ── Routers ───────────────────────────────────────────────────────────────
    prefix = "/api/v1"
    app.include_router(health.router, prefix=prefix, tags=["health"])
    app.include_router(overview.router, prefix=prefix, tags=["overview"])
    app.include_router(demo.router, prefix=prefix, tags=["demo"])
    app.include_router(connectors.router, prefix=prefix, tags=["connectors"])
    app.include_router(sources.router, prefix=prefix, tags=["sources"])
    app.include_router(inventory.router, prefix=prefix, tags=["inventory"])
    app.include_router(manifests.router, prefix=prefix, tags=["manifests"])
    app.include_router(coverage.router, prefix=prefix, tags=["coverage"])
    app.include_router(drills.router, prefix=prefix, tags=["drills"])
    app.include_router(reports.router, prefix=prefix, tags=["reports"])
    app.include_router(audit.router, prefix=prefix, tags=["audit"])

    return app


app = create_app()
