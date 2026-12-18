"""Secure encrypted token storage for RECOVERX cloud connectors.

Priority order for persistence:
1. OS Keychain via ``keyring`` (when installed and backed by a real keyring).
2. AES-256-GCM encrypted file under ``RECOVERX_DATA_DIR/secrets/`` (when
   ``cryptography`` is installed), with a ``0o600`` local key file.
3. Windows DPAPI (``CryptProtectData`` / ``CryptUnprotectData``) encrypted file
   under ``RECOVERX_DATA_DIR/secrets/`` when running on Windows without the
   optional ``cloud`` extra installed.

Never stores OAuth tokens in plaintext or SQLite, and redacts secret fields in
``__repr__`` / ``__str__``.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_ACCOUNT_KEY = "gdrive_default"
_SERVICE_NAME = "recoverx-gdrive"


class TokenStorageUnavailableError(RuntimeError):
    """Raised when no encrypted token storage backend is available."""


class TokenStorageCorruptError(RuntimeError):
    """Raised when stored encrypted tokens or metadata are corrupted or unreadable."""


@dataclass
class TokenRecord:
    """In-memory representation of an OAuth token bundle with redacted repr."""

    access_token: str
    refresh_token: str | None = None
    expires_at: datetime | None = None
    scope: str = ""
    account_email: str | None = None
    token_type: str = "Bearer"  # noqa: S105

    def __repr__(self) -> str:
        return (
            "TokenRecord("
            f"access_token='***REDACTED***', "
            f"refresh_token={'***REDACTED***' if self.refresh_token else None}, "
            f"expires_at={self.expires_at!r}, "
            f"scope={self.scope!r}, "
            f"account_email={self.account_email!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()

    def is_expired(self, leeway_seconds: int = 60) -> bool:
        """Return True if the access token is expired or within leeway of expiry."""
        if self.expires_at is None:
            return False
        exp = (
            self.expires_at
            if self.expires_at.tzinfo is not None
            else self.expires_at.replace(tzinfo=UTC)
        )
        now = datetime.now(UTC)
        return (exp - now).total_seconds() <= leeway_seconds

    def to_json(self) -> str:
        """Serialize token record to JSON for encrypted storage."""
        payload = {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "scope": self.scope,
            "account_email": self.account_email,
            "token_type": self.token_type,
        }
        return json.dumps(payload, sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> TokenRecord:
        """Deserialize a JSON string retrieved from encrypted storage."""
        data = json.loads(raw)
        if not isinstance(data, dict) or not data.get("access_token"):
            raise ValueError("Invalid token record payload.")
        expires_raw = data.get("expires_at")
        expires_at = datetime.fromisoformat(expires_raw) if expires_raw else None
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        return cls(
            access_token=str(data["access_token"]),
            refresh_token=data.get("refresh_token"),
            expires_at=expires_at,
            scope=str(data.get("scope") or ""),
            account_email=data.get("account_email"),
            token_type=str(data.get("token_type") or "Bearer"),
        )


def _keyring_available() -> bool:
    """Return True if keyring is installed and has a real non-null backend."""
    try:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring

        kr = keyring.get_keyring()
        if isinstance(kr, FailKeyring):
            return False
        if type(kr).__name__.lower().startswith("null"):
            return False
        return True
    except Exception:
        return False


def _cryptography_available() -> bool:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401

        return True
    except Exception:
        return False


def _dpapi_available() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes  # noqa: F401

        return hasattr(ctypes, "windll") and hasattr(ctypes.windll, "crypt32")
    except Exception:
        return False


def _dpapi_protect(plaintext: bytes) -> bytes:
    """Encrypt bytes using Windows DPAPI (CurrentUser scope)."""
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = DataBlob(len(plaintext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = DataBlob()

    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "RECOVERX Google Drive Token",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptProtectData failed")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt bytes using Windows DPAPI (CurrentUser scope)."""
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = DataBlob(len(ciphertext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = DataBlob()

    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptUnprotectData failed")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class TokenStore:
    """Fail-closed encrypted token store using keychain, AES-GCM, or DPAPI."""

    def __init__(
        self,
        secrets_dir: Path | None = None,
        backend: str | None = None,
    ) -> None:
        self._secrets_dir = (secrets_dir or get_settings().secrets_dir).resolve()
        self._backend = backend or self._detect_backend()

    @property
    def backend_name(self) -> str:
        """Return active encrypted backend identifier."""
        return self._backend

    @staticmethod
    def _detect_backend() -> str:
        if _keyring_available():
            return "keyring"
        if _cryptography_available():
            return "aes_gcm"
        if _dpapi_available():
            return "dpapi"
        return "unavailable"

    def _ensure_secrets_dir(self) -> Path:
        self._secrets_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._secrets_dir, 0o700)
        except OSError:
            pass
        return self._secrets_dir

    def _safe_filename(self, account_key: str) -> str:
        cleaned = "".join(ch for ch in account_key if ch.isalnum() or ch in ("_", "-"))
        if not cleaned:
            raise ValueError("Invalid token account key")
        return cleaned

    def _aes_key_path(self) -> Path:
        return self._ensure_secrets_dir() / ".recoverx_token.key"

    def _get_or_create_aes_key(self) -> bytes:
        key_path = self._aes_key_path()
        if key_path.exists():
            return base64.b64decode(key_path.read_bytes().strip())
        key = os.urandom(32)
        key_path.write_bytes(base64.b64encode(key))
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key

    def _enc_path(self, account_key: str, ext: str) -> Path:
        return self._ensure_secrets_dir() / f"{self._safe_filename(account_key)}.{ext}"

    def save(self, record: TokenRecord, account_key: str = DEFAULT_ACCOUNT_KEY) -> None:
        """Encrypt and persist a TokenRecord; raises if no encrypted backend exists."""
        payload = record.to_json()
        if self._backend == "keyring":
            import keyring

            keyring.set_password(_SERVICE_NAME, account_key, payload)
            return

        if self._backend == "aes_gcm":
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            key = self._get_or_create_aes_key()
            nonce = os.urandom(12)
            ct = AESGCM(key).encrypt(nonce, payload.encode("utf-8"), None)
            out_path = self._enc_path(account_key, "enc")
            out_path.write_bytes(base64.b64encode(nonce + ct))
            try:
                os.chmod(out_path, 0o600)
            except OSError:
                pass
            return

        if self._backend == "dpapi":
            blob = _dpapi_protect(payload.encode("utf-8"))
            out_path = self._enc_path(account_key, "dpapi")
            out_path.write_bytes(blob)
            try:
                os.chmod(out_path, 0o600)
            except OSError:
                pass
            return

        raise TokenStorageUnavailableError(
            "No encrypted token storage backend available. "
            "Install optional 'cloud' dependencies (keyring / cryptography) "
            "or run on Windows with DPAPI enabled."
        )

    def load(self, account_key: str = DEFAULT_ACCOUNT_KEY) -> TokenRecord | None:
        """Load and decrypt a stored TokenRecord, or return None if absent.

        Raises:
            TokenStorageCorruptError: If stored credentials cannot be decrypted or parsed.
        """
        corrupt_msg = (
            "Stored Google Drive credentials are corrupted or unreadable. "
            "Please reconnect Google Drive."
        )
        if self._backend == "keyring":
            import keyring

            try:
                raw = keyring.get_password(_SERVICE_NAME, account_key)
                if not raw:
                    return None
                return TokenRecord.from_json(raw)
            except Exception as exc:
                logger.warning(
                    "Corrupted or unreadable keyring credential (%s).",
                    type(exc).__name__,
                )
                raise TokenStorageCorruptError(corrupt_msg) from exc

        if self._backend == "aes_gcm":
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            path = self._secrets_dir / f"{self._safe_filename(account_key)}.enc"
            if not path.exists():
                return None
            try:
                raw_bytes = base64.b64decode(path.read_bytes(), validate=True)
                if len(raw_bytes) < 28:
                    raise ValueError("Encrypted token payload too short.")
                nonce, ct = raw_bytes[:12], raw_bytes[12:]
                key = self._get_or_create_aes_key()
                plaintext = AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
                return TokenRecord.from_json(plaintext)
            except Exception as exc:
                logger.warning(
                    "Corrupted or unreadable AES-GCM token file (%s).",
                    type(exc).__name__,
                )
                raise TokenStorageCorruptError(corrupt_msg) from exc

        if self._backend == "dpapi":
            path = self._secrets_dir / f"{self._safe_filename(account_key)}.dpapi"
            if not path.exists():
                return None
            try:
                plaintext = _dpapi_unprotect(path.read_bytes()).decode("utf-8")
                return TokenRecord.from_json(plaintext)
            except Exception as exc:
                logger.warning(
                    "Corrupted or unreadable DPAPI token file (%s).",
                    type(exc).__name__,
                )
                raise TokenStorageCorruptError(corrupt_msg) from exc

        return None

    def delete(self, account_key: str = DEFAULT_ACCOUNT_KEY) -> None:
        """Delete stored tokens if present."""
        if self._backend == "keyring":
            import keyring

            try:
                keyring.delete_password(_SERVICE_NAME, account_key)
            except Exception as exc:
                logger.debug("Keyring delete ignored during disconnect: %s", type(exc).__name__)
            return

        for ext in ("enc", "dpapi"):
            path = self._secrets_dir / f"{self._safe_filename(account_key)}.{ext}"
            if path.exists():
                path.unlink()

    def status_summary(self) -> dict[str, Any]:
        """Return safe non-secret token store metadata."""
        return {"backend": self._backend, "available": self._backend != "unavailable"}
