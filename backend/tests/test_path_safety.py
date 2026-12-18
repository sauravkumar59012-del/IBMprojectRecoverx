"""
Tests for path safety utilities (path traversal, symlink escape, etc.)

These are the most critical security tests in the suite.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.path_safety import PathSafetyError, resolve_safe, assert_no_symlink_escape


# ── resolve_safe ──────────────────────────────────────────────────────────────

class TestResolveSafe:
    def test_valid_path_inside_root(self, tmp_path):
        (tmp_path / "sub").mkdir()
        result = resolve_safe(tmp_path / "sub" / "file.txt", tmp_path)
        assert str(result).startswith(str(tmp_path))

    def test_path_traversal_rejected(self, tmp_path):
        malicious = tmp_path / "sub" / ".." / ".." / "etc" / "passwd"
        with pytest.raises(PathSafetyError):
            resolve_safe(malicious, tmp_path)

    def test_double_dot_string_rejected(self, tmp_path):
        with pytest.raises(PathSafetyError):
            resolve_safe(Path(str(tmp_path) + "/../../etc/passwd"), tmp_path)

    def test_root_itself_is_allowed(self, tmp_path):
        # Listing the root dir is OK
        result = resolve_safe(tmp_path, tmp_path)
        assert result == tmp_path.resolve()

    def test_sibling_directory_rejected(self, tmp_path):
        sibling = tmp_path.parent / "sibling"
        with pytest.raises(PathSafetyError):
            resolve_safe(sibling, tmp_path)

    def test_url_encoded_traversal_safe(self, tmp_path):
        # pathlib does NOT percent-decode: '%2e%2e' is treated as a literal
        # directory name, not as '..'.  On Windows, Path.resolve() appends
        # the literal '%2e%2e' segment as a child of tmp_path, so the resolved
        # path is INSIDE the root — resolve_safe correctly allows it (it's
        # just an oddly-named subdirectory, not a traversal).
        # This test documents the actual behavior: no exception is raised,
        # and the path resolves to a subdirectory of tmp_path.
        # URL-decoded traversal (actual '..') is tested by test_path_traversal_rejected.
        malicious = Path(str(tmp_path) + "/%2e%2e/etc")
        try:
            result = resolve_safe(malicious, tmp_path)
            # If no exception, verify the result is inside the root
            assert str(result).startswith(str(tmp_path.resolve()))
        except PathSafetyError:
            # On some OS/Python combinations the path resolves outside root; that is
            # also acceptable behavior — it means the guard works.
            pass

    def test_null_byte_in_path(self, tmp_path):
        # Null byte behavior in Path strings is OS and Python-version dependent.
        # On some platforms Path() raises ValueError for null bytes; on others
        # the OS silently truncates at the null byte.
        # We document the actual behavior: on Python 3.13 / Windows, Path() does
        # not raise for null bytes in strings, but filesystem operations fail.
        # The important thing is that the security guarantee relies on the
        # allowlist check (startswith), not on null byte rejection.
        # This test documents the boundary: either an exception is raised OR
        # the resolved path is still inside the root.
        malicious_str = str(tmp_path) + "/file\x00.txt"
        try:
            result = resolve_safe(Path(malicious_str), tmp_path)
            # If no exception: verify result is inside root (truncated at null byte)
            assert str(result).startswith(str(tmp_path.resolve()))
        except (PathSafetyError, ValueError, OSError):
            pass  # Exception is also acceptable


# ── assert_no_symlink_escape ──────────────────────────────────────────────────

class TestSymlinkEscape:
    @pytest.mark.skipif(os.name == "nt", reason="Symlink creation requires elevated privileges on Windows")
    def test_symlink_inside_root_is_ok(self, tmp_path):
        target = tmp_path / "real_file.txt"
        target.write_text("hello")
        link = tmp_path / "link.txt"
        link.symlink_to(target)
        # Should not raise
        assert_no_symlink_escape(link, tmp_path)

    @pytest.mark.skipif(os.name == "nt", reason="Symlink creation requires elevated privileges on Windows")
    def test_symlink_escaping_root_is_rejected(self, tmp_path):
        outside = tmp_path.parent / "outside.txt"
        outside.write_text("secret")
        link = tmp_path / "escape_link.txt"
        link.symlink_to(outside)
        with pytest.raises(PathSafetyError):
            assert_no_symlink_escape(link, tmp_path)

    @pytest.mark.skipif(os.name == "nt", reason="Symlink creation requires elevated privileges on Windows")
    def test_nested_symlink_escaping_root_is_rejected(self, tmp_path):
        subdir = tmp_path / "sub"
        subdir.mkdir()
        outside_dir = tmp_path.parent / "outside_dir"
        outside_dir.mkdir(exist_ok=True)
        (outside_dir / "secret.txt").write_text("secret")
        link = subdir / "escape_dir"
        link.symlink_to(outside_dir)
        with pytest.raises(PathSafetyError):
            assert_no_symlink_escape(link / "secret.txt", tmp_path)
