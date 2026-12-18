"""Tests for core.torrent — bdecode, TorrentInfo, and the Lite rule."""

from __future__ import annotations

import pytest

from core.collections import EXODOS
from core.torrent import TorrentFile, TorrentInfo, _bdecode, default_is_lite

_is_lite = default_is_lite


class TestBdecode:
    """Tests for the _bdecode bencode decoder."""

    def test_decode_int(self):
        data = b"i42e"
        result, end = _bdecode(data)
        assert result == 42
        assert end == len(data)

    def test_decode_negative_int(self):
        data = b"i-1e"
        result, end = _bdecode(data)
        assert result == -1
        assert end == len(data)

    def test_decode_zero_int(self):
        data = b"i0e"
        result, end = _bdecode(data)
        assert result == 0
        assert end == len(data)

    def test_decode_string(self):
        data = b"5:hello"
        result, end = _bdecode(data)
        assert result == b"hello"
        assert end == len(data)

    def test_decode_empty_string(self):
        data = b"0:"
        result, end = _bdecode(data)
        assert result == b""
        assert end == len(data)

    def test_decode_list(self):
        data = b"l4:spami42ee"
        result, end = _bdecode(data)
        assert result == [b"spam", 42]
        assert end == len(data)

    def test_decode_dict(self):
        data = b"d4:spami42ee"
        result, end = _bdecode(data)
        assert result == {b"spam": 42}
        assert end == len(data)

    def test_decode_nested_structure(self):
        data = b"d5:filesll4:spami42eee5:helloi10e4:infod4:name4:testee"
        result, end = _bdecode(data)
        assert isinstance(result, dict)
        assert b"files" in result
        assert b"info" in result
        assert end == len(data)

    def test_decode_list_with_dict(self):
        data = b"ld4:namei1eed4:namei2eee"
        result, end = _bdecode(data)
        assert result == [{b"name": 1}, {b"name": 2}]
        assert end == len(data)


class TestTorrentInfoSelectLite:
    """Tests for TorrentInfo.select_lite()."""

    def test_select_lite_basic(self):
        files = [
            TorrentFile(1, "Content/IFBooks.zip", 1000),
            TorrentFile(2, "Content/Dependencies/vc_redist.exe", 500),
            TorrentFile(3, "Content/GameData/eXoDOS/game.zip", 800),
            TorrentFile(4, "eXo/util/unzip.exe", 200),
            TorrentFile(5, "eXo/util/util.zip", 300),
            TorrentFile(6, "README.txt", 150),
            TorrentFile(7, "setup.bat", 100),
            TorrentFile(8, "eXo/eXoDOS/game.zip", 900),
        ]
        info = TorrentInfo(name="test", files=files)
        lite_indices = info.select_lite(EXODOS)
        # Content/IFBooks.zip (1), eXo/util/util.zip (5), README.txt (6) are lite
        # Content/Dependencies/ (2), Content/GameData/ (3), eXo/util/unzip.exe (4),
        # setup.bat (7), eXo/eXoDOS/game.zip (8) are NOT lite
        assert lite_indices == [1, 5, 6]

    def test_select_lite_empty(self):
        info = TorrentInfo(name="empty", files=[])
        assert info.select_lite(EXODOS) == []


class TestTorrentInfoSelectGame:
    """Tests for TorrentInfo.select_game()."""

    def test_select_game_by_filename(self):
        files = [
            TorrentFile(1, "Content/IFBooks.zip", 1000),
            TorrentFile(2, "eXo/eXoDOS/Dune (1992).zip", 5000),
            TorrentFile(3, "eXo/eXoDOS/Dune 2 (1992).zip", 6000),
        ]
        info = TorrentInfo(name="test", files=files)
        result = info.select_game("Dune (1992).zip")
        assert result == [2]

    def test_select_game_case_insensitive(self):
        files = [
            TorrentFile(1, "eXo/eXoDOS/MyGame (1990).ZIP", 1000),
        ]
        info = TorrentInfo(name="test", files=files)
        result = info.select_game("mygame (1990).zip")
        assert result == [1]

    def test_select_game_no_match(self):
        files = [
            TorrentFile(1, "eXo/eXoDOS/Game (1990).zip", 1000),
        ]
        info = TorrentInfo(name="test", files=files)
        result = info.select_game("NonExistent (2000).zip")
        assert result == []


class TestTorrentInfoSizes:
    """Tests for TorrentInfo.lite_size() and total_size()."""

    def test_total_size(self):
        files = [
            TorrentFile(1, "Content/IFBooks.zip", 1000),
            TorrentFile(2, "eXo/eXoDOS/game.zip", 2000),
        ]
        info = TorrentInfo(name="test", files=files)
        assert info.total_size() == 3000

    def test_lite_size(self):
        files = [
            TorrentFile(1, "Content/IFBooks.zip", 1000),
            TorrentFile(2, "eXo/eXoDOS/game.zip", 2000),
            TorrentFile(3, "README.txt", 500),
        ]
        info = TorrentInfo(name="test", files=files)
        # IFBooks.zip and README.txt are lite; game.zip is not
        assert info.lite_size(EXODOS) == 1500

    def test_lite_size_empty(self):
        info = TorrentInfo(name="empty", files=[])
        assert info.lite_size(EXODOS) == 0


class TestIsLite:
    """Tests for the _is_lite path filter function."""

    def test_content_game_data_excluded(self):
        assert _is_lite(["Content", "GameData", "eXoDOS", "game.zip"]) is False

    def test_content_dependencies_excluded(self):
        assert _is_lite(["Content", "Dependencies", "vc_redist.exe"]) is False

    def test_content_dependencies_exe_excluded(self):
        assert _is_lite(["Content", "Dependencies", "dotnet.exe"]) is False

    def test_content_launchbox_excluded(self):
        assert _is_lite(["Content", "LaunchBox.zip"]) is False

    def test_content_zip_included(self):
        assert _is_lite(["Content", "IFBooks.zip"]) is True

    def test_content_magazine_included(self):
        assert _is_lite(["Content", "Magazines.zip"]) is True

    def test_content_bare_placeholder_excluded(self):
        assert _is_lite(["Content", "GameData"]) is False

    def test_content_bare_excluded(self):
        assert _is_lite(["Content"]) is False

    def test_util_zip_included(self):
        assert _is_lite(["eXo", "util", "util.zip"]) is True

    def test_util_unzip_exe_excluded(self):
        assert _is_lite(["eXo", "util", "unzip.exe"]) is False

    def test_root_txt_included(self):
        assert _is_lite(["README.txt"]) is True

    def test_root_pdf_included(self):
        assert _is_lite(["catalogue.pdf"]) is True

    def test_root_bat_excluded(self):
        assert _is_lite(["setup.bat"]) is False

    def test_root_exe_excluded(self):
        assert _is_lite(["installer.exe"]) is False

    def test_root_placeholder_excluded(self):
        assert _is_lite(["VERSION"]) is False

    def test_game_zip_not_lite(self):
        assert _is_lite(["eXo", "eXoDOS", "Game (1995).zip"]) is False

    def test_empty_parts(self):
        assert _is_lite([]) is False

    def test_util_unzip_exe_via_bat_extension(self):
        assert _is_lite(["eXo", "util", "script.bat"]) is False
