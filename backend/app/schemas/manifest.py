"""RECOVERX — Manifest schemas."""
from __future__ import annotations

import re

from pydantic import Field, field_validator, model_validator

from app.schemas.common import RXBaseModel

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class ManifestEntry(RXBaseModel):
    """Single entry within a manifest JSON file."""

    relative_path: str = Field(..., min_length=1, max_length=1024)
    size_bytes: int = Field(..., ge=0)
    modified_at: str = Field(..., min_length=1, max_length=64)
    sha256: str | None = None  # May be absent → UNKNOWN during verification

    @field_validator("relative_path")
    @classmethod
    def _validate_relative_path(cls, v: str) -> str:
        if "\x00" in v:
            raise ValueError("relative_path must not contain null bytes.")
        normalized = v.replace("\\", "/")
        if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
            raise ValueError("relative_path must be relative, not absolute.")
        parts = [p for p in normalized.split("/") if p]
        if not parts or any(p in (".", "..") for p in parts):
            raise ValueError("relative_path must not contain traversal segments.")
        return "/".join(parts)

    @field_validator("sha256")
    @classmethod
    def _validate_sha256(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not _SHA256_RE.match(v):
            raise ValueError("sha256 must be a 64-character hexadecimal digest.")
        return v.lower()


class ManifestCreate(RXBaseModel):
    """Body for POST /api/v1/manifests — creates manifest from a scan."""

    source_id: str
    scan_id: str
    name: str = Field(..., min_length=1, max_length=255)


class ManifestImport(RXBaseModel):
    """
    Body for POST /api/v1/manifests/import — imports an existing JSON manifest
    from a file inside the registered source root or directly via entries.
    """

    source_id: str
    name: str = Field(..., min_length=1, max_length=255)
    file_path: str | None = None
    entries: list[ManifestEntry] | None = None

    @model_validator(mode="after")
    def _require_one_input(self) -> ManifestImport:
        if bool(self.file_path) == bool(self.entries is not None):
            raise ValueError("Provide exactly one of 'file_path' or 'entries'.")
        return self


class ManifestOut(RXBaseModel):
    id: str
    source_id: str
    name: str
    file_path: str
    self_digest: str
    created_at: str
    entry_count: int

    @classmethod
    def from_orm_redacted(cls, manifest) -> ManifestOut:
        from app.config import get_settings
        from app.core.path_safety import redact_managed_path

        settings = get_settings()
        safe_path = redact_managed_path(
            manifest.file_path, settings.manifests_dir, "manifests"
        )
        return cls(
            id=manifest.id,
            source_id=manifest.source_id,
            name=manifest.name,
            file_path=safe_path or f"manifests/{manifest.id}.json",
            self_digest=manifest.self_digest,
            created_at=manifest.created_at,
            entry_count=manifest.entry_count,
        )
