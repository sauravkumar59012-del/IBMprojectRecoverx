"""RECOVERX — Cloud connector status & OAuth 2.0 PKCE API routes.

GET  /api/v1/connectors/gdrive/status          -> current Google Drive OAuth status
POST /api/v1/connectors/gdrive/oauth/start     -> build Google OAuth PKCE authorization URL
GET  /api/v1/connectors/gdrive/oauth/callback  -> handle Google OAuth callback & store tokens
POST /api/v1/connectors/gdrive/disconnect      -> revoke and delete stored Google Drive tokens
"""
from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.config import get_settings
from app.core.token_store import TokenStorageUnavailableError
from app.services import audit_service, gdrive_oauth_service

router = APIRouter()


class GDriveStatusOut(BaseModel):
    provider: str
    configured: bool
    status: str
    account_email: str | None = None
    scopes: list[str] = []
    expires_at: str | None = None
    token_storage_backend: str
    error_detail: str | None = None


class OAuthStartOut(BaseModel):
    authorization_url: str


class DisconnectOut(BaseModel):
    status: str
    revoked: bool


def _wants_json(request: Request, format_param: str | None) -> bool:
    if format_param == "json":
        return True
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


def _frontend_redirect(params: dict[str, str]) -> RedirectResponse:
    base = get_settings().recoverx_frontend_url.rstrip("/")
    return RedirectResponse(
        url=f"{base}/sources?{urlencode(params)}",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/connectors/gdrive/status", response_model=GDriveStatusOut)
def get_gdrive_status():
    """Return non-sensitive Google Drive OAuth connection status."""
    return gdrive_oauth_service.get_connection_status()


@router.post("/connectors/gdrive/oauth/start", response_model=OAuthStartOut)
def start_gdrive_oauth():
    """Start official Google OAuth 2.0 PKCE flow and return authorization URL."""
    try:
        auth_url, _state = gdrive_oauth_service.build_authorization_url()
        return OAuthStartOut(authorization_url=auth_url)
    except gdrive_oauth_service.OAuthConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get("/connectors/gdrive/oauth/callback")
def gdrive_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    format: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Handle Google OAuth redirect, exchange code+PKCE verifier, and persist encrypted token."""
    wants_json = _wants_json(request, format)

    if error:
        safe_reason = "access_denied" if error == "access_denied" else "oauth_error"
        audit_service.record_event(
            db,
            audit_service.AuditEventType.CLOUD_AUTH_FAILED,
            f"Google Drive OAuth authorization returned error ({safe_reason}).",
        )
        if wants_json:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"status": "error", "reason": safe_reason},
            )
        return _frontend_redirect({"gdrive": "error", "reason": safe_reason})

    if not state or not code:
        if wants_json:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"status": "error", "reason": "missing_params"},
            )
        return _frontend_redirect({"gdrive": "error", "reason": "missing_params"})

    try:
        result = gdrive_oauth_service.exchange_code_for_tokens(
            db,
            code=code,
            state=state,
        )
    except gdrive_oauth_service.OAuthStateError as exc:
        if wants_json:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _frontend_redirect({"gdrive": "error", "reason": "invalid_state"})
    except gdrive_oauth_service.OAuthConfigError as exc:
        if wants_json:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return _frontend_redirect({"gdrive": "error", "reason": "not_configured"})
    except TokenStorageUnavailableError as exc:
        if wants_json:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return _frontend_redirect({"gdrive": "error", "reason": "token_storage_unavailable"})
    except gdrive_oauth_service.OAuthExchangeError as exc:
        if wants_json:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _frontend_redirect({"gdrive": "error", "reason": "exchange_failed"})

    if wants_json:
        return result
    return _frontend_redirect({"gdrive": "connected"})


@router.post("/connectors/gdrive/disconnect", response_model=DisconnectOut)
def disconnect_gdrive(db: Session = Depends(get_db)):
    """Revoke and delete stored Google Drive OAuth credentials."""
    return gdrive_oauth_service.disconnect(db)
