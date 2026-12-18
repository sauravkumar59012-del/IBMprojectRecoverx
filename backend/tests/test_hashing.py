"""Tests for chunked SHA-256 hashing."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.core.hashing import hash_file, hash_bytes


class TestHashFile:
    def test_known_hash(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_bytes(b"hello world")
        expected = hashlib.sha256(b"hello world").hexdigest()
        assert hash_file(f) == expected

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.txt"
        f.write_bytes(b"")
        expected = hashlib.sha256(b"").hexdigest()
        assert hash_file(f) == expected

    def test_large_file_streamed(self, tmp_path):
        """Verify that a file larger than one chunk is hashed correctly."""
        data = b"X" * (65_536 * 3 + 100)  # 3+ chunks
        f = tmp_path / "large.bin"
        f.write_bytes(data)
        expected = hashlib.sha256(data).hexdigest()
        assert hash_file(f) == expected

    def test_file_not_found_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            hash_file(tmp_path / "missing.txt")

    def test_directory_raises(self, tmp_path):
        with pytest.raises(IsADirectoryError):
            hash_file(tmp_path)

    def test_hash_is_64_hex_chars(self, tmp_path):
        f = tmp_path / "data.bin"
        f.write_bytes(b"data")
        result = hash_file(f)
        assert len(result) == 64
        assert all(c in "0123456789abcdef" for c in result)

    def test_different_content_different_hash(self, tmp_path):
        f1 = tmp_path / "a.txt"
        f2 = tmp_path / "b.txt"
        f1.write_bytes(b"content A")
        f2.write_bytes(b"content B")
        assert hash_file(f1) != hash_file(f2)


class TestHashBytes:
    def test_known_hash(self):
        expected = hashlib.sha256(b"test").hexdigest()
        assert hash_bytes(b"test") == expected

    def test_empty(self):
        expected = hashlib.sha256(b"").hexdigest()
        assert hash_bytes(b"") == expected
