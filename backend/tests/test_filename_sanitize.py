"""Tests for filename sanitization."""
from __future__ import annotations

import pytest

from app.core.filename_sanitize import sanitize_filename, is_safe_filename


class TestSanitizeFilename:
    def test_normal_filename_unchanged(self):
        assert sanitize_filename("annual_report_2024.txt") == "annual_report_2024.txt"

    def test_null_byte_replaced(self):
        result = sanitize_filename("file\x00.txt")
        assert "\x00" not in result
        assert result == "file_.txt"

    def test_path_separator_forward_slash(self):
        result = sanitize_filename("../etc/passwd")
        assert "/" not in result
        assert ".." not in result

    def test_path_separator_backslash(self):
        result = sanitize_filename("..\\windows\\system32")
        assert "\\" not in result

    def test_windows_reserved_con(self):
        result = sanitize_filename("CON")
        assert result != "CON"
        assert "CON" in result  # prefixed with _

    def test_windows_reserved_nul(self):
        result = sanitize_filename("NUL")
        assert result != "NUL"

    def test_windows_reserved_aux(self):
        result = sanitize_filename("AUX")
        assert result != "AUX"

    def test_windows_reserved_com1(self):
        result = sanitize_filename("COM1")
        assert result != "COM1"

    def test_windows_reserved_lpt9(self):
        result = sanitize_filename("LPT9")
        assert result != "LPT9"

    def test_control_chars_replaced(self):
        result = sanitize_filename("file\x01\x1f.txt")
        assert "\x01" not in result
        assert "\x1f" not in result

    def test_leading_dot_stripped(self):
        result = sanitize_filename(".hidden")
        assert not result.startswith(".")

    def test_trailing_space_stripped(self):
        result = sanitize_filename("file ")
        assert not result.endswith(" ")

    def test_empty_string_returns_underscore(self):
        assert sanitize_filename("") == "_"

    def test_only_dots_returns_underscore(self):
        assert sanitize_filename("...") == "_"

    def test_case_insensitive_reserved(self):
        assert sanitize_filename("con") != "con"
        assert sanitize_filename("Con.txt") != "Con.txt"


class TestIsSafeFilename:
    def test_safe_filename(self):
        assert is_safe_filename("report_2024.txt") is True

    def test_unsafe_filename(self):
        assert is_safe_filename("CON") is False
        assert is_safe_filename("file/path.txt") is False
        assert is_safe_filename("file\x00.txt") is False
