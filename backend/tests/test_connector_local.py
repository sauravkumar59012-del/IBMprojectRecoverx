"""
Tests for the LocalFolderConnector.

Covers:
- list_items discovers all files
- list_items skips symlinks pointing outside root (on POSIX)
- copy_to_test_area copies correctly
- copy_to_test_area rejects path traversal in relative_path
- copy_to_test_area never overwrites existing file
- validate_config rejects non-existent path
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.connectors.base import BackupItemData, Capability, ConnectorError
from app.connectors.local import LocalFolderConnector


def make_item(source_id, relative_path, size=4):
    return BackupItemData(
        source_id=source_id,
        provider="local",
        item_id=relative_path,
        relative_path=relative_path,
        size_bytes=size,
        modified_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
    )


class TestLocalFolderConnector:
    def test_capabilities(self, tmp_path):
        c = LocalFolderConnector("src-1", tmp_path)
        assert Capability.COPY in c.capabilities
        assert Capability.LIST_ITEMS in c.capabilities
        assert Capability.DOWNLOAD not in c.capabilities

    def test_validate_config_ok(self, tmp_path):
        c = LocalFolderConnector("src-1", tmp_path)
        c.validate_config()  # Should not raise

    def test_validate_config_nonexistent(self, tmp_path):
        c = LocalFolderConnector("src-1", tmp_path / "missing")
        with pytest.raises(ValueError):
            c.validate_config()

    def test_validate_config_file_not_dir(self, tmp_path):
        f = tmp_path / "file.txt"
        f.write_text("x")
        c = LocalFolderConnector("src-1", f)
        with pytest.raises(ValueError):
            c.validate_config()

    def test_list_items_discovers_files(self, tmp_path):
        (tmp_path / "a.txt").write_text("hello")
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.txt").write_text("world")
        c = LocalFolderConnector("src-1", tmp_path)
        items = c.list_items()
        paths = {i.relative_path for i in items}
        assert "a.txt" in paths
        assert "sub/b.txt" in paths

    def test_list_items_no_directories_returned(self, tmp_path):
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "file.txt").write_text("x")
        c = LocalFolderConnector("src-1", tmp_path)
        items = c.list_items()
        # No item should have a path that is a directory
        for item in items:
            assert not (tmp_path / item.relative_path).is_dir()

    def test_list_items_uses_forward_slash_paths(self, tmp_path):
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "file.txt").write_text("x")
        c = LocalFolderConnector("src-1", tmp_path)
        items = c.list_items()
        for item in items:
            assert "\\" not in item.relative_path

    @pytest.mark.skipif(os.name == "nt", reason="Symlink requires elevated privileges on Windows")
    def test_list_items_skips_escaping_symlink(self, tmp_path):
        outside = tmp_path.parent / "outside_file.txt"
        outside.write_text("secret")
        link = tmp_path / "escape.txt"
        link.symlink_to(outside)
        (tmp_path / "normal.txt").write_text("hello")

        c = LocalFolderConnector("src-1", tmp_path)
        items = c.list_items()
        paths = {i.relative_path for i in items}
        assert "escape.txt" not in paths
        assert "normal.txt" in paths

    def test_copy_to_test_area_copies_file(self, tmp_path):
        src = tmp_path / "source"
        src.mkdir()
        (src / "data.txt").write_bytes(b"content")
        dest = tmp_path / "dest"
        dest.mkdir()

        c = LocalFolderConnector("src-1", src)
        item = make_item("src-1", "data.txt", size=7)
        result = c.copy_to_test_area(item, dest)
        assert result.exists()
        assert result.read_bytes() == b"content"

    def test_copy_to_test_area_no_overwrite(self, tmp_path):
        src = tmp_path / "source"
        src.mkdir()
        (src / "data.txt").write_bytes(b"content")
        dest = tmp_path / "dest"
        dest.mkdir()
        (dest / "data.txt").write_bytes(b"existing")

        c = LocalFolderConnector("src-1", src)
        item = make_item("src-1", "data.txt")
        with pytest.raises(ConnectorError, match="already exists"):
            c.copy_to_test_area(item, dest)

    def test_copy_to_test_area_path_traversal_rejected(self, tmp_path):
        src = tmp_path / "source"
        src.mkdir()
        dest = tmp_path / "dest"
        dest.mkdir()
        (src / "file.txt").write_bytes(b"x")

        c = LocalFolderConnector("src-1", src)
        # Relative path with traversal
        item = make_item("src-1", "../outside.txt")
        with pytest.raises(ConnectorError):
            c.copy_to_test_area(item, dest)

    def test_copy_to_test_area_preserves_subdirectory_structure(self, tmp_path):
        src = tmp_path / "source"
        src.mkdir()
        (src / "sub").mkdir()
        (src / "sub" / "nested.txt").write_bytes(b"nested")
        dest = tmp_path / "dest"
        dest.mkdir()

        c = LocalFolderConnector("src-1", src)
        item = make_item("src-1", "sub/nested.txt", size=6)
        result = c.copy_to_test_area(item, dest)
        assert result == dest / "sub" / "nested.txt"
        assert result.read_bytes() == b"nested"
