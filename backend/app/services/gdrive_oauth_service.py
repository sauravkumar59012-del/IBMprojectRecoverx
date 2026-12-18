"""Google OAuth 2.0 Authorization Code + PKCE service for RECOVERX."""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import TokenExpiredError
from app.core.token_store import (
    DEFAULT_ACCOUNT_KEY,
    TokenRecord,
    TokenStorageCorruptError,
    TokenStore,
)
from app.services.audit_service import AuditEventType, record_event

logger = logging.getLogger(__name__)

GDRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"  # noqa: S105
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GOOGLE_DRIVE_ABOUT_ENDPOINT = "https://www.googleapis.com/drive/v3/about"

_STATE_TTL_SECONDS = 600
_OAUTH_TIMEOUT = httpx.Timeout(30.0, connect=15.0)


class OAuthConfigError(RuntimeError):
    """Raised when Google OAuth client credentials are not configured."""


class OAuthStateError(ValueError):
    """Raised when the OAuth CSRF state parameter is missing, invalid, or expired."""


class OAuthExchangeError(RuntimeError):
    """Raised when Google returns an error during token exchange."""


@dataclass
class _PendingState:
    code_verifier: str
    expires_at: float


class OAuthStateStore:
    """Thread-safe, single-use, TTL-enforcing in-memory store for PKCE/CSRF state."""

    def __init__(self, ttl_seconds: int = _STATE_TTL_SECONDS) -> None:
        self._ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._entries: dict[str, _PendingState] = {}

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, v in self._entries.items() if v.expires_at <= now]
        for key in expired:
            del self._entries[key]

    def put(self, state: str, code_verifier: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            self._entries[state] = _PendingState(
                code_verifier=code_verifier,
                expires_at=now + self._ttl_seconds,
            )

    def pop(self, state: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            entry = self._entries.pop(state, None)
            if entry is None or entry.expires_at <= now:
                return None
            return entry.code_verifier

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_default_state_store = OAuthStateStore()
_refresh_lock = threading.Lock()


def generate_code_verifier() -> str:
    """Return an RFC 7636 cryptographically random code_verifier (86 chars)."""
    return secrets.token_urlsafe(64)


def derive_code_challenge(code_verifier: str) -> str:
    """Return the S256 BASE64URL(SHA256(verifier)) PKCE code challenge."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _require_oauth_config() -> tuple[str, str, str]:
    settings = get_settings()
    if not settings.google_oauth_configured:
        raise OAuthConfigError(
            settings.google_oauth_validation_message
            or (
                "Google Drive OAuth is not configured. Set RECOVERX_GOOGLE_CLIENT_ID and "
                "RECOVERX_GOOGLE_CLIENT_SECRET in the backend environment."
            )
        )
    return (
        settings.recoverx_google_client_id or "",
        settings.recoverx_google_client_secret or "",
        settings.recoverx_google_redirect_uri,
    )


def build_authorization_url(
    state_store: OAuthStateStore | None = None,
) -> tuple[str, str]:
    """Generate a Google OAuth 2.0 PKCE authorization URL and CSRF state token."""
    client_id, _, redirect_uri = _require_oauth_config()
    store = state_store or _default_state_store

    state = secrets.token_urlsafe(32)
    verifier = generate_code_verifier()
    challenge = derive_code_challenge(verifier)
    store.put(state, verifier)

    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": GDRIVE_READONLY_SCOPE,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    url = f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}"
    return url, state


def _fetch_drive_user_email(access_token: str, client: httpx.Client) -> str | None:
    """Fetch authenticated Google Drive user email with least-privilege scope."""
    try:
        resp = client.get(
            GOOGLE_DRIVE_ABOUT_ENDPOINT,
            params={"fields": "user(emailAddress,displayName)"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code == 200:
            user = resp.json().get("user") or {}
            email = user.get("emailAddress")
            return str(email) if email else None
    except Exception:
        logger.debug("Optional Drive user email lookup failed; continuing without email.")
    return None


def exchange_code_for_tokens(
    db: Session,
    code: str,
    state: str,
    *,
    state_store: OAuthStateStore | None = None,
    token_store: TokenStore | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Validate OAuth callback state, exchange code + PKCE verifier, and store tokens."""
    store = state_store or _default_state_store
    tstore = token_store or TokenStore()

    verifier = store.pop(state)
    if not verifier:
        record_event(
            db,
            event_type=AuditEventType.CLOUD_AUTH_FAILED,
            description="Google Drive OAuth callback rejected due to invalid or expired state.",
        )
        raise OAuthStateError(
            "Invalid or expired OAuth state parameter. Please try connecting again."
        )

    if not code or not code.strip():
        record_event(
            db,
            event_type=AuditEventType.CLOUD_AUTH_FAILED,
            description="Google Drive OAuth callback did not include an authorization code.",
        )
        raise OAuthExchangeError("Missing authorization code from Google OAuth callback.")

    client_id, client_secret, redirect_uri = _require_oauth_config()
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=_OAUTH_TIMEOUT)
    try:
        resp = client.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "code_verifier": verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        if resp.status_code >= 400:
            err_code = "token_exchange_failed"
            try:
                err_code = str(resp.json().get("error") or err_code)
            except Exception as exc:
                logger.debug("Could not parse token error body: %s", type(exc).__name__)
            record_event(
                db,
                event_type=AuditEventType.CLOUD_AUTH_FAILED,
                description=f"Google Drive OAuth token exchange failed ({err_code}).",
            )
            raise OAuthExchangeError(f"Google OAuth token exchange failed: {err_code}")

        data = resp.json()
        access_token = str(data.get("access_token") or "")
        if not access_token:
            record_event(
                db,
                event_type=AuditEventType.CLOUD_AUTH_FAILED,
                description="Google Drive OAuth response omitted access_token.",
            )
            raise OAuthExchangeError("Google OAuth response did not include an access token.")

        expires_in = int(data.get("expires_in") or 3600)
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
        account_email = _fetch_drive_user_email(access_token, client)

        record = TokenRecord(
            access_token=access_token,
            refresh_token=data.get("refresh_token"),
            expires_at=expires_at,
            scope=str(data.get("scope") or GDRIVE_READONLY_SCOPE),
            account_email=account_email,
            token_type=str(data.get("token_type") or "Bearer"),
        )
        tstore.save(record, DEFAULT_ACCOUNT_KEY)

        acct_label = account_email or "authenticated account"
        record_event(
            db,
            event_type=AuditEventType.CLOUD_CONNECTED,
            description=f"Connected Google Drive read-only OAuth ({acct_label}).",
        )
        return {
            "status": "connected",
            "account_email": account_email,
            "scopes": [s for s in record.scope.split() if s],
            "expires_at": expires_at.isoformat(),
        }
    finally:
        if owns_client:
            client.close()


def refresh_access_token(
    *,
    token_store: TokenStore | None = None,
    http_client: httpx.Client | None = None,
) -> TokenRecord:
    """Refresh an expired Google OAuth access token using the stored refresh token."""
    tstore = token_store or TokenStore()
    try:
        existing = tstore.load(DEFAULT_ACCOUNT_KEY)
    except TokenStorageCorruptError as exc:
        raise TokenExpiredError(str(exc)) from exc
    if existing is None:
        raise TokenExpiredError("Google Drive is not connected.")
    if not existing.refresh_token:
        raise TokenExpiredError(
            "Google Drive token expired and no refresh token is stored. Please reconnect."
        )

    client_id, client_secret, _ = _require_oauth_config()
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=_OAUTH_TIMEOUT)
    try:
        resp = client.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": existing.refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code >= 400:
            err_code = "refresh_failed"
            try:
                err_code = str(resp.json().get("error") or err_code)
            except Exception as exc:
                logger.debug("Could not parse token error body: %s", type(exc).__name__)
            raise TokenExpiredError(
                f"Google Drive token refresh failed ({err_code}). Please reconnect."
            )

        data = resp.json()
        access_token = str(data.get("access_token") or "")
        if not access_token:
            raise TokenExpiredError("Google OAuth refresh response did not contain access_token.")

        expires_in = int(data.get("expires_in") or 3600)
        updated = TokenRecord(
            access_token=access_token,
            refresh_token=data.get("refresh_token") or existing.refresh_token,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
            scope=str(data.get("scope") or existing.scope or GDRIVE_READONLY_SCOPE),
            account_email=existing.account_email,
            token_type=str(data.get("token_type") or existing.token_type or "Bearer"),
        )
        tstore.save(updated, DEFAULT_ACCOUNT_KEY)
        return updated
    finally:
        if owns_client:
            client.close()


def get_valid_access_token(
    *,
    force_refresh: bool = False,
    token_store: TokenStore | None = None,
    http_client: httpx.Client | None = None,
) -> str:
    """Return a valid Google OAuth access token, refreshing automatically when needed."""
    tstore = token_store or TokenStore()
    with _refresh_lock:
        try:
            record = tstore.load(DEFAULT_ACCOUNT_KEY)
        except TokenStorageCorruptError as exc:
            raise TokenExpiredError(str(exc)) from exc
        if record is None:
            raise TokenExpiredError("Google Drive is not connected.")
        if force_refresh or record.is_expired():
            record = refresh_access_token(token_store=tstore, http_client=http_client)
        return record.access_token


def disconnect(
    db: Session,
    *,
    token_store: TokenStore | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Revoke stored Google OAuth tokens (best-effort) and remove them from TokenStore."""
    tstore = token_store or TokenStore()
    try:
        record = tstore.load(DEFAULT_ACCOUNT_KEY)
    except TokenStorageCorruptError:
        record = None
    revoked = False

    if record is not None:
        token_to_revoke = record.refresh_token or record.access_token
        owns_client = http_client is None
        client = http_client or httpx.Client(timeout=_OAUTH_TIMEOUT)
        try:
            resp = client.post(GOOGLE_REVOKE_ENDPOINT, params={"token": token_to_revoke})
            revoked = resp.status_code == 200
        except Exception:
            logger.debug(
                "Best-effort token revocation failed; proceeding with local delete."
            )
        finally:
            if owns_client:
                client.close()

    tstore.delete(DEFAULT_ACCOUNT_KEY)
    record_event(
        db,
        event_type=AuditEventType.CLOUD_DISCONNECTED,
        description="Disconnected Google Drive OAuth and cleared stored credentials.",
    )
    return {"status": "disconnected", "revoked": revoked}


def get_connection_status(*, token_store: TokenStore | None = None) -> dict[str, Any]:
    """Return non-sensitive Google Drive OAuth connection status for UI and health checks."""
    tstore = token_store or TokenStore()
    storage_info = tstore.status_summary()
    settings = get_settings()
    configured = settings.google_oauth_configured

    if not configured:
        return {
            "provider": "gdrive",
            "configured": False,
            "status": "not_configured",
            "account_email": None,
            "scopes": [],
            "expires_at": None,
            "token_storage_backend": storage_info["backend"],
            "error_detail": settings.google_oauth_validation_message,
        }

    try:
        record = tstore.load(DEFAULT_ACCOUNT_KEY)
    except TokenStorageCorruptError as exc:
        return {
            "provider": "gdrive",
            "configured": True,
            "status": "token_expired",
            "account_email": None,
            "scopes": [],
            "expires_at": None,
            "token_storage_backend": storage_info["backend"],
            "error_detail": str(exc),
        }

    if record is None:
        return {
            "provider": "gdrive",
            "configured": True,
            "status": "disconnected",
            "account_email": None,
            "scopes": [],
            "expires_at": None,
            "token_storage_backend": storage_info["backend"],
            "error_detail": None,
        }

    is_usable = (not record.is_expired(leeway_seconds=0)) or bool(record.refresh_token)
    return {
        "provider": "gdrive",
        "configured": True,
        "status": "connected" if is_usable else "token_expired",
        "account_email": record.account_email,
        "scopes": [s for s in record.scope.split() if s],
        "expires_at": record.expires_at.isoformat() if record.expires_at else None,
        "token_storage_backend": storage_info["backend"],
        "error_detail": (
            None
            if is_usable
            else (
                "Google Drive access token expired and no refresh token is stored. "
                "Please reconnect Google Drive."
            )
        ),
    }
