"""
RECOVERX — BackupConnector abstract base class and Capability enum.

Every source connector must subclass BackupConnector and declare its
supported capabilities via the `capabilities` property.  The service layer
uses this to decide which operations are safe to call on a given connector.

Capabilities are split into two copy methods:
  - copy_to_test_area: filesystem copy (LocalFolderConnector)
  - download_to_test_area: network download (cloud connectors, Phase 6+)

This separation means local tests do not need to mock any network I/O.
"""
from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional


# ── Capability declarations ───────────────────────────────────────────────────

class Capability(str, enum.Enum):
    LIST_ITEMS = "list_items"
    GET_METADATA = "get_metadata"
    COPY = "copy_to_test_area"           # filesystem copy
    DOWNLOAD = "download_to_test_area"   # network download (cloud)
    GET_VERSIONS = "get_versions"


# ── Normalized item model (in-memory, not ORM) ───────────────────────────────

@dataclass
class BackupItemData:
    """Normalized in-memory representation of a discovered backup item."""
    source_id: str
    provider: str
    item_id: str               # stable per-item ID (relative_path for local)
    relative_path: str         # forward-slash path relative to source root
    size_bytes: int
    modified_at: datetime
    version_id: Optional[str] = None
    content_available: bool = True


# ── Version info ──────────────────────────────────────────────────────────────

@dataclass
class VersionInfo:
    version_id: str
    modified_at: datetime
    size_bytes: int


# ── Abstract base ─────────────────────────────────────────────────────────────

class BackupConnector(ABC):
    """
    Abstract base class for all RECOVERX backup source connectors.

    Subclasses declare which capabilities they support.  The service layer
    checks `capabilities` before calling any optional method.
    """

    @property
    @abstractmethod
    def capabilities(self) -> frozenset[Capability]:
        """Return the set of capabilities this connector supports."""

    @abstractmethod
    def validate_config(self) -> None:
        """
        Validate the connector's configuration.

        Raises:
            ValueError: If the configuration is invalid (e.g. root path does
                        not exist, credentials missing).
        """

    @abstractmethod
    def list_items(self) -> list[BackupItemData]:
        """
        Return all backup items discoverable through this connector.

        Only files are returned — directories are not items.
        Symlinks that escape the allowed root are silently skipped.

        Raises:
            ConnectorError: On unrecoverable scan error.
        """

    @abstractmethod
    def get_item_metadata(self, item_id: str) -> BackupItemData:
        """
        Return current metadata for a single item.

        Raises:
            ItemNotFoundError: If the item no longer exists.
            ConnectorError: On other errors.
        """

    def copy_to_test_area(self, item: BackupItemData, dest_dir: Path) -> Path:
        """
        Copy *item* into *dest_dir* using filesystem operations.

        Only implemented by LocalFolderConnector.
        Cloud connectors raise NotImplementedError.

        Returns the absolute Path of the copied file inside dest_dir.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support copy_to_test_area. "
            f"Use download_to_test_area for cloud connectors."
        )

    def download_to_test_area(self, item: BackupItemData, dest_dir: Path) -> Path:
        """
        Download *item* from the provider into *dest_dir*.

        Only implemented by cloud connectors (Phase 6+).
        Local connectors raise NotImplementedError.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support download_to_test_area. "
            f"Use copy_to_test_area for local connectors."
        )

    def get_versions(self, item_id: str) -> list[VersionInfo]:
        """Return available versions for *item_id* (capability-gated)."""
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support get_versions."
        )


# ── Connector exceptions ──────────────────────────────────────────────────────

class ConnectorError(Exception):
    """Unrecoverable error from a connector operation."""


class ItemNotFoundError(ConnectorError):
    """The requested item no longer exists at the source."""


class TokenExpiredError(ConnectorError):
    """OAuth access/refresh token expired or was revoked."""


class RateLimitError(ConnectorError):
    """Upstream API rate limit exceeded even after retries."""


class PermissionDeniedError(ConnectorError):
    """Access denied or insufficient OAuth scope for the requested resource."""


class UnsupportedItemError(ConnectorError):
    """Item content cannot be directly backed up or downloaded (e.g., native Google Doc)."""
