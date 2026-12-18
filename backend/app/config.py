"""
RECOVERX — Application configuration.

All settings are read from environment variables (or a .env file).
Pydantic Settings validates types on startup; the app will refuse to start
if a required value is missing or malformed.
"""
from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_PROJECT_ROOT.parent / ".env", _PROJECT_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────────────────────
    app_name: str = "RECOVERX"
    app_version: str = "0.1.0"
    recoverx_env: str = "development"

    # ── Filesystem ───────────────────────────────────────────────────────────
    # Base directory for all RECOVERX-managed data: DB file, test runs,
    # exported manifests, exported reports.  Created on startup if absent.
    recoverx_data_dir: Path = Path("./recoverx_data")

    # Comma-separated list of approved parent directories for local sources.
    # Empty in development uses safe local defaults (project test_data/data and
    # system temp directory). Wildcard "*" and filesystem roots are rejected.
    recoverx_allowed_roots: str = ""

    # Maximum size of a single file that may be copied during a drill.
    # Checked BEFORE the copy begins (via stat) to prevent DoS via large files.
    max_file_size_bytes: int = 524_288_000  # 500 MiB

    # ── Database ─────────────────────────────────────────────────────────────
    # Defaults to a SQLite file inside recoverx_data_dir.
    # Can be overridden to use a different SQLite path.
    recoverx_database_url: str = ""

    # ── CORS ─────────────────────────────────────────────────────────────────
    # Comma-separated list of allowed origins.
    # Wildcard "*" is NEVER allowed.
    recoverx_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # ── Google Drive OAuth 2.0 (optional; local mode works without these) ────
    recoverx_google_client_id: str = ""
    recoverx_google_client_secret: str = ""
    recoverx_google_redirect_uri: str = (
        "http://localhost:8000/api/v1/connectors/gdrive/oauth/callback"
    )
    recoverx_frontend_url: str = "http://localhost:5173"

    # ── Computed properties ───────────────────────────────────────────────────
    @model_validator(mode="after")
    def _resolve_database_url(self) -> Settings:
        if not self.recoverx_database_url:
            db_path = self.recoverx_data_dir.resolve() / "recoverx.db"
            self.recoverx_database_url = f"sqlite:///{db_path}"
        return self

    @field_validator("recoverx_allowed_roots")
    @classmethod
    def _validate_allowed_roots(cls, v: str) -> str:
        roots = [r.strip() for r in v.split(",") if r.strip()]
        for raw in roots:
            if raw == "*":
                raise ValueError(
                    "Wildcard '*' is not permitted in RECOVERX_ALLOWED_ROOTS."
                )
            resolved = Path(raw).resolve()
            if resolved == Path(resolved.anchor):
                raise ValueError(
                    "Filesystem root cannot be registered in RECOVERX_ALLOWED_ROOTS."
                )
        return v

    @field_validator("recoverx_cors_origins")
    @classmethod
    def _reject_wildcard_cors(cls, v: str) -> str:
        origins = [o.strip() for o in v.split(",") if o.strip()]
        for origin in origins:
            if origin == "*":
                raise ValueError(
                    "Wildcard '*' CORS origin is not permitted. "
                    "Set RECOVERX_CORS_ORIGINS to explicit origins."
                )
        return v

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.recoverx_cors_origins.split(",") if o.strip()]

    @property
    def allowed_roots_list(self) -> list[Path]:
        """
        Return canonical allowed root directories for local source registration.

        If RECOVERX_ALLOWED_ROOTS is configured, only those directories are
        permitted. Otherwise, in development/test mode, safe project data dirs
        and the OS temp directory (used by test suites) are permitted.
        """
        explicit = [
            Path(r.strip()).resolve()
            for r in self.recoverx_allowed_roots.split(",")
            if r.strip()
        ]
        if explicit:
            return explicit

        defaults = [
            (_PROJECT_ROOT / "test_data").resolve(),
            (_PROJECT_ROOT / "data").resolve(),
            Path("./test_data").resolve(),
            Path("./data").resolve(),
        ]
        if self.recoverx_env.lower() != "production":
            defaults.append(Path(tempfile.gettempdir()).resolve())

        # Deduplicate preserving order while excluding filesystem roots
        seen: set[Path] = set()
        result: list[Path] = []
        for candidate in defaults:
            if candidate != Path(candidate.anchor) and candidate not in seen:
                seen.add(candidate)
                result.append(candidate)
        return result

    @property
    def test_runs_dir(self) -> Path:
        return self.recoverx_data_dir.resolve() / "test_runs"

    @property
    def manifests_dir(self) -> Path:
        return self.recoverx_data_dir.resolve() / "manifests"

    @property
    def reports_dir(self) -> Path:
        return self.recoverx_data_dir.resolve() / "reports"

    @property
    def secrets_dir(self) -> Path:
        return self.recoverx_data_dir.resolve() / "secrets"

    @property
    def google_oauth_missing_vars(self) -> list[str]:
        """Return missing or placeholder Google OAuth environment variable names."""
        missing: list[str] = []
        cid = self.recoverx_google_client_id.strip()
        if not cid or cid.startswith("your-client-id"):
            missing.append("RECOVERX_GOOGLE_CLIENT_ID")
        csec = self.recoverx_google_client_secret.strip()
        if not csec or csec == "your-client-secret":
            missing.append("RECOVERX_GOOGLE_CLIENT_SECRET")
        if not self.recoverx_google_redirect_uri.strip():
            missing.append("RECOVERX_GOOGLE_REDIRECT_URI")
        return missing

    @property
    def google_oauth_configured(self) -> bool:
        return len(self.google_oauth_missing_vars) == 0

    @property
    def google_oauth_validation_message(self) -> str | None:
        missing = self.google_oauth_missing_vars
        if not missing:
            return None
        return (
            f"Google Drive OAuth is not configured: missing {', '.join(missing)}. "
            "Add them to recoverx/.env (see .env.example) and restart the backend."
        )

    def ensure_dirs(self) -> None:
        """Create all RECOVERX-managed directories on startup."""
        for d in (
            self.recoverx_data_dir.resolve(),
            self.test_runs_dir,
            self.manifests_dir,
            self.reports_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
