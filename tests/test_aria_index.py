"""Tests for core.aria_index — index loading, size parsing, and building."""

from __future__ import annotations

import os
import tempfile

import pytest

from core.aria_index import (
    GameEntry,
    _format_size,
    _parse_size,
    build_aria2c_command,
    build_index,
    find_aria2c,
    load_index,
    lookup_game,
)


class TestParseSize:
    """Tests for _parse_size()."""

    def test_parse_mib(self):
        human, nbytes = _parse_size("45 MiB (47185920)")
        assert human == "45 MiB"
        assert nbytes == 47185920

    def test_parse_gib(self):
        human, nbytes = _parse_size("5.9 GiB (6,436,799,422)")
        assert human == "5.9 GiB"
        assert nbytes == 6436799422

    def test_parse_kib(self):
        human, nbytes = _parse_size("351 KiB (360,060)")
        assert human == "351 KiB"
        assert nbytes == 360060

    def test_parse_bytes(self):
        human, nbytes = _parse_size("150 B (150)")
        assert human == "150 B"
        assert nbytes == 150

    def test_parse_unrecognized(self):
        human, nbytes = _parse_size("unknown format")
        assert human == "unknown format"
        assert nbytes == 0

    def test_parse_whitespace(self):
        human, nbytes = _parse_size("  45 MiB (47185920)  ")
        assert human == "45 MiB"
        assert nbytes == 47185920


class TestLoadIndex:
    """Tests for load_index()."""

    def test_load_index_basic(self, tmp_index_txt):
        index = load_index(str(tmp_index_txt))
        assert len(index) == 4  # Game A, Game B, No Media Game, IFBooks
        assert "Game A (1990)" in index
        assert "Game B (1991)" in index
        assert "No Media Game (1992)" in index
        assert "IFBooks" in index

    def test_load_index_nonexistent(self):
        index = load_index("/nonexistent/path/index.txt")
        assert index == {}

    def test_load_index_game_with_media(self, tmp_index_txt):
        index = load_index(str(tmp_index_txt))
        entry = index["Game A (1990)"]
        assert entry.game_index == 1
        assert entry.game_size_bytes == 10485760
        assert entry.media_index == 8
        assert entry.media_size_bytes == 1048576

    def test_load_index_no_media_game_with_media(self, tmp_index_txt):
        index = load_index(str(tmp_index_txt))
        entry = index["No Media Game (1992)"]
        assert entry.game_index == 10
        assert entry.media_index == 11
        assert entry.media_size_bytes == 512000

    def test_load_index_ignores_non_zip(self, tmp_index_txt):
        index = load_index(str(tmp_index_txt))
        # README.txt and catalogue.pdf should not be in the index
        assert "README.txt" not in index
        assert "catalogue.pdf" not in index


class TestBuildIndex:
    """Tests for build_index()."""

    def test_build_index_from_torrent(self, tmp_torrent, tmp_path):
        output = tmp_path / "aria" / "index.txt"
        count = build_index(str(tmp_torrent), str(output))
        assert count > 0
        assert output.exists()
        content = output.read_text()
        # Should have one line per file in the torrent
        lines = [line for line in content.strip().split("\n") if line]
        assert len(lines) == count

    def test_build_index_creates_directories(self, tmp_torrent, tmp_path):
        output = tmp_path / "deep" / "nested" / "aria" / "index.txt"
        count = build_index(str(tmp_torrent), str(output))
        assert count > 0
        assert output.exists()


class TestLookupGame:
    """Tests for lookup_game()."""

    def test_lookup_existing(self, tmp_index_txt):
        index = load_index(str(tmp_index_txt))
        entry = lookup_game("Game A (1990)", index)
        assert entry is not None
        assert entry.game_index == 1

    def test_lookup_missing(self, tmp_index_txt):
        index = load_index(str(tmp_index_txt))
        entry = lookup_game("NonExistent (2000)", index)
        assert entry is None


class TestGameEntry:
    """Tests for GameEntry.total_size_str."""

    def test_total_size_str_no_media(self):
        entry = GameEntry(
            game_index=1,
            game_size_str="45 MiB",
            game_size_bytes=47185920,
            media_index=0,
            media_size_str="",
            media_size_bytes=0,
        )
        assert entry.total_size_str == "45 MiB"

    def test_total_size_str_with_media(self):
        entry = GameEntry(
            game_index=1,
            game_size_str="10 MiB",
            game_size_bytes=10485760,
            media_index=8,
            media_size_str="1 MiB",
            media_size_bytes=1048576,
        )
        assert entry.total_size_str == "11 MiB"

    def test_total_size_str_large(self):
        entry = GameEntry(
            game_index=1,
            game_size_str="5.0 GiB",
            game_size_bytes=5368709120,
            media_index=8,
            media_size_str="512 MiB",
            media_size_bytes=536870912,
        )
        assert entry.total_size_str == "5.5 GiB"

    def test_total_size_str_bytes(self):
        entry = GameEntry(
            game_index=1,
            game_size_str="150 B",
            game_size_bytes=150,
            media_index=0,
            media_size_str="",
            media_size_bytes=0,
        )
        assert entry.total_size_str == "150 B"


class TestFormatSize:
    """Tests for _format_size()."""

    def test_format_bytes(self):
        assert _format_size(150) == "150 B"

    def test_format_kib(self):
        assert _format_size(1024) == "1 KiB"

    def test_format_mib(self):
        result = _format_size(1048576)
        assert result == "1 MiB"

    def test_format_gib(self):
        result = _format_size(1073741824)
        assert result == "1.0 GiB"


class TestFindAria2c:
    """Tests for find_aria2c()."""

    def test_returns_string_or_none(self):
        result = find_aria2c()
        assert result is None or isinstance(result, str)


class TestBuildAria2cCommand:
    """Tests for build_aria2c_command()."""

    def test_build_command(self):
        cmd = build_aria2c_command(
            aria2c_cmd="aria2c",
            torrent_path="/path/to/test.torrent",
            files=[(1, "Game (1990).zip"), (8, "Media (1990).zip")],
        )
        assert "aria2c" in cmd
        assert "--select-file=1,8" in cmd
        assert "--index-out=1=Game (1990).zip" in cmd
        assert "--index-out=8=Media (1990).zip" in cmd
        assert "--file-allocation=none" in cmd
        assert "--allow-overwrite=true" in cmd
        assert "--seed-time=0" in cmd
        assert "/path/to/test.torrent" in cmd
