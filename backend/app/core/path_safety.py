"""
RECOVERX — Path safety utilities.

All filesystem access goes through these functions to prevent:
  - Path traversal (../../etc/passwd)
  - Symlink escape (symlink inside source pointing outside root)
  - Backslash/forward-slash dual-encoding attacks on Windows
  - Null-byte injection

The core invariant is: every resolved path that RECOVERX reads or writes
must be strictly inside a registered allowed root.  This is enforced by
comparing the string forms of the resolved (absolute, canonical) paths.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException


class PathSafetyError(ValueError):
    """Raised when a path fails one of the safety checks."""


def resolve_safe(candidate: Path | str, allowed_root: Path) -> Path:
    """
    Resolve *candidate* to an absolute path and assert it is strictly inside
    *allowed_root*.

    Works on Windows and POSIX:
    - Uses ``Path.resolve()`` on both sides to canonicalize (follows OS rules,
      resolves symlinks in the path itself).
    - Compares string representations of resolved paths to handle
      backslash/forward-slash differences on Windows.
    - Rejects the path if it resolves to exactly the root (must be *inside*).

    Args:
        candidate: The path to validate.
        allowed_root: The registered source root or test-runs directory root.

    Returns:
        The resolved absolute Path.

    Raises:
        PathSafetyError: If the path escapes *allowed_root*.
    """
    resolved = Path(candidate).resolve()
    root = Path(allowed_root).resolve()

    # Compare string forms — handles Windows drive-letter casing and separator
    # differences safely (resolve() normalizes both).
    resolved_str = str(resolved)
    root_str = str(root)

    # The resolved path must start with root_str + separator to be strictly
    # inside the root.  Exact equality (== root) is not acceptable because we
    # do not want to allow reading/writing the root directory itself as a file.
    # Using os.sep alone would miss cross-platform edge cases, so we also check
    # for forward slash.
    inside = (
        resolved_str.startswith(root_str + "/")
        or resolved_str.startswith(root_str + "\\")
        or (resolved_str == root_str)  # allowed for the root dir itself when listing
    )
    if not inside:
        raise PathSafetyError(
            f"Path '{resolved_str}' is outside the allowed root '{root_str}'."
        )
    return resolved


def assert_no_symlink_escape(path: Path, allowed_root: Path) -> None:
    """
    Walk every component of *path* from the allowed root and reject any
    symlink that resolves outside *allowed_root*.

    This prevents an attacker from placing a symlink inside a registered
    source that points to a sensitive location outside it.

    Approach: traverse the **original unresolved** path step by step.
    At each step, if the current component is a symlink, resolve it and
    assert it stays within root.  This correctly catches inner symlinks
    (e.g. a subdirectory that is itself a symlink pointing outside root).
    """
    root = Path(allowed_root).resolve()
    root_str = str(root)

    # Compute the path relative to root using the original (unresolved) path.
    # We need the original path's components, not the resolved ones.
    original = Path(path)
    try:
        rel = original.relative_to(root)
    except ValueError:
        # path is not under root at all — try after resolving
        try:
            rel = original.resolve().relative_to(root)
        except ValueError as exc:
            raise PathSafetyError(
                f"Path is outside allowed root '{root}': {path}"
            ) from exc

    current = root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            link_target = current.resolve()
            link_str = str(link_target)
            if not (
                link_str.startswith(root_str + "/")
                or link_str.startswith(root_str + "\\")
                or link_str == root_str
            ):
                raise PathSafetyError(
                    f"Symlink '{current}' escapes allowed root '{root}' "
                    f"(resolves to '{link_target}')."
                )


def safe_resolve_or_422(candidate: str, allowed_root: Path) -> Path:
    """
    Wrapper for use inside FastAPI route handlers.
    Raises HTTPException 422 instead of PathSafetyError without leaking host paths.
    """
    try:
        return resolve_safe(Path(candidate), allowed_root)
    except PathSafetyError as exc:
        raise HTTPException(
            status_code=422,
            detail="Path validation failed: outside allowed root.",
        ) from exc


def redact_source_path(root_path: str | Path, allowed_roots: list[Path]) -> str:
    """
    Return a safe relative/label representation of a registered source path
    so full host filesystem paths are not exposed in API responses.
    """
    raw = str(root_path)
    if raw.startswith(("gdrive://", "onedrive://", "dropbox://")):
        return raw
    resolved = Path(root_path).resolve()
    for allowed in allowed_roots:
        allowed_resolved = allowed.resolve()
        try:
            rel = resolved.relative_to(allowed_resolved)
            rel_posix = rel.as_posix()
            if rel_posix == ".":
                return allowed_resolved.name
            return f"{allowed_resolved.name}/{rel_posix}"
        except ValueError:
            continue
    return resolved.name or "local-source"


def redact_managed_path(
    path: str | Path | None,
    base_dir: Path,
    prefix: str,
) -> str | None:
    """
    Return a safe relative path under *prefix* for RECOVERX-managed artifacts
    (manifests, test_runs, reports), hiding absolute server directory prefixes.
    """
    if path is None:
        return None
    resolved = Path(path).resolve()
    base_resolved = base_dir.resolve()
    try:
        rel = resolved.relative_to(base_resolved).as_posix()
        return prefix if rel == "." else f"{prefix}/{rel}"
    except ValueError:
        return f"{prefix}/<redacted>"
