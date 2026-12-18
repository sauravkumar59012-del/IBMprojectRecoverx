"""
RECOVERX — Chunked SHA-256 hashing utility.

Files are streamed in fixed-size chunks to avoid loading large files into
memory. The chunk size (64 KiB) is a balance between syscall overhead and
memory pressure. It is never configurable by the caller — this prevents
a DoS attempt via an enormous chunk size request.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

CHUNK_SIZE = 65_536  # 64 KiB — fixed, not caller-configurable


def hash_file(path: Path) -> str:
    """
    Compute the SHA-256 hex digest of a file by streaming it in chunks.

    Args:
        path: Absolute Path to the file. Must exist and be a regular file.

    Returns:
        Lowercase hex string of the SHA-256 digest (64 characters).

    Raises:
        FileNotFoundError: If the path does not exist.
        IsADirectoryError: If the path is a directory.
        OSError: For any other filesystem error.
    """
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if path.is_dir():
        raise IsADirectoryError(f"Path is a directory, not a file: {path}")

    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def hash_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest of an in-memory bytes object."""
    return hashlib.sha256(data).hexdigest()
