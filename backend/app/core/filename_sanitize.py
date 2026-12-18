"""
RECOVERX — Filename sanitization.

Prevents unsafe filenames from being used as destination filenames during
recovery drills. The sanitizer is applied to the *destination* filename only
— source paths are protected by the path-safety allowlist, not by filename
rewriting.

Unsafe patterns handled:
- Null bytes (can truncate filenames on some systems)
- Path separators in filename components (/ and \\)
- Windows reserved device names (CON, PRN, AUX, NUL, COM1–COM9, LPT1–LPT9)
- Leading/trailing dots and spaces (Windows compatibility)
- Control characters (0x00–0x1F)
"""
from __future__ import annotations

import re
import unicodedata

# Windows reserved names (case-insensitive)
_WINDOWS_RESERVED = re.compile(
    r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..+)?$",
    re.IGNORECASE,
)

# Characters not allowed in filenames on any supported OS
_UNSAFE_CHARS = re.compile(r'[/\\:\*\?"<>\|]')


def sanitize_filename(name: str) -> str:
    """
    Return a filesystem-safe version of *name* suitable for use as a
    destination filename inside a RECOVERX test directory.

    - Replaces null bytes and control characters with underscore.
    - Replaces path separators and forbidden shell chars with underscore.
    - Strips leading/trailing dots and spaces (Windows compatibility).
    - Renames Windows reserved device names by prepending an underscore.
    - Returns '_' if the result would be empty.
    """
    if not name:
        return "_"

    # Normalize unicode (NFC) to prevent homoglyph attacks.
    name = unicodedata.normalize("NFC", name)

    # Replace control characters (including null byte)
    name = "".join("_" if ord(c) < 32 else c for c in name)

    # Replace forbidden characters
    name = _UNSAFE_CHARS.sub("_", name)

    # Strip leading/trailing dots and spaces
    name = name.strip(". ")

    # Rename Windows reserved device names
    if _WINDOWS_RESERVED.match(name):
        name = "_" + name

    return name or "_"


def is_safe_filename(name: str) -> bool:
    """Return True if *name* would survive sanitization unchanged."""
    return sanitize_filename(name) == name
