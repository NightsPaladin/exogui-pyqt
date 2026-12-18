"""Tests for per-collection Lite file selection rules.

Fixtures are built from the real torrent files on disk when available,
otherwise embedded as literal file lists.  The point is to verify the
*selection* (which torrent entries are Lite), not bencoding.
"""

from __future__ import annotations

import os
import sys

import pytest

from core.collections import (
    EXOAPPLEIIGS,
    EXODOS,
    EXODREAMM,
    EXOIF,
    EXOSCUMMVM,
    EXOWIN3X,
    EXOWIN9X,
)
from core.torrent import TorrentFile, TorrentInfo, default_is_lite, parse

# Real torrent files live in the parent of the exogui-pyqt directory.
_TORRENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _parse_or_embed(name: str, fallback_files: list[tuple[str, int]]) -> TorrentInfo:
    """Parse the real torrent if present, else build from embedded file list."""
    path = os.path.join(_TORRENT_DIR, f"{name}.torrent")
    if os.path.isfile(path):
        return parse(path)
    files = [TorrentFile(i + 1, p, s) for i, (p, s) in enumerate(fallback_files)]
    return TorrentInfo(name=name, files=files)


# ── Representative path tests for all 7 collections ──────────────────────────

# (collection, parts, expected)
REPRESENTATIVE_CASES = [
    # ── eXoDOS ──
    (EXODOS,      ["Content", "XODOSMetadata.zip"],         True),
    (EXODOS,      ["Content", "!DOSmetadata.zip"],          True),
    (EXODOS,      ["Content", "LaunchBox.zip"],             False),
    (EXODOS,      ["Content", "GameData", "eXoDOS", "x.zip"], False),
    (EXODOS,      ["Content", "Dependencies", "vc.exe"],    False),
    (EXODOS,      ["eXo", "util", "utilDOS.zip"],           True),
    (EXODOS,      ["eXo", "util", "unzip.exe"],             False),
    (EXODOS,      ["eXo", "eXoDOS", "Dune (1992).zip"],     False),
    (EXODOS,      ["eXoDOS ReadMe.txt"],                    True),
    (EXODOS,      ["Setup eXoDOS.bat"],                     False),
    (EXODOS,      ["eXoDOS Catalog.pdf"],                   True),

    # ── eXoWin3x ──
    (EXOWIN3X,    ["Content", "XOWin3xMetadata.zip"],       True),
    (EXOWIN3X,    ["Content", "!Win3Xmetadata.zip"],        True),
    (EXOWIN3X,    ["Content", "LaunchBox.zip"],             False),
    (EXOWIN3X,    ["eXo", "util", "utilWin3x.zip"],         True),
    (EXOWIN3X,    ["eXo", "eXoWin3x", "Game (1990).zip"],   False),
    (EXOWIN3X,    ["eXoWin3x ReadMe.txt"],                  True),
    (EXOWIN3X,    ["Setup eXoWin3x.bat"],                   False),

    # ── eXoScummVM ──
    (EXOSCUMMVM,  ["Content", "XOScummVMMetadata.zip"],     True),
    (EXOSCUMMVM,  ["Content", "!ScummVMmetadata.zip"],      True),
    (EXOSCUMMVM,  ["Content", "LaunchBox.zip"],             False),
    (EXOSCUMMVM,  ["eXo", "util", "utilScummVM.zip"],       True),
    (EXOSCUMMVM,  ["eXo", "eXoScummVM", "Game (1995).zip"], False),
    (EXOSCUMMVM,  ["Don't Readme.txt"],                     True),
    (EXOSCUMMVM,  ["Setup eXoScummVM.bat"],                 False),

    # ── eXoAppleIIGS ──
    (EXOAPPLEIIGS, ["Content", "XOAppleIIGSMetadata.zip"],  True),
    (EXOAPPLEIIGS, ["Content", "!AppleIIGSmetadata.zip"],   True),
    (EXOAPPLEIIGS, ["Content", "Mag!AppleIIGS.zip"],        True),
    (EXOAPPLEIIGS, ["Content", "AppleIIGS"],                False),  # zero-byte placeholder
    (EXOAPPLEIIGS, ["Content", "LaunchBox.zip"],            False),
    (EXOAPPLEIIGS, ["eXo", "util", "utilAIIgs.zip"],        True),
    (EXOAPPLEIIGS, ["eXo", "eXoAppleIIGS", "Game (1985).zip"], False),
    (EXOAPPLEIIGS, ["eXoAppleIIGS Manual.pdf"],             True),
    (EXOAPPLEIIGS, ["Setup eXoAppleIIGS.bat"],              False),

    # ── eXoWin9x ──
    (EXOWIN9X,    ["Content", "XOWin9xMetadata.zip"],       True),
    (EXOWIN9X,    ["Content", "!Win9Xmetadata.zip"],        True),
    (EXOWIN9X,    ["Content", "LaunchBox.zip"],             False),
    (EXOWIN9X,    ["eXo", "util", "utilWin9x.zip"],         True),
    (EXOWIN9X,    ["eXo", "util", "unzip.exe"],             False),
    (EXOWIN9X,    ["eXo", "eXoWin9x", "Game (1995).zip"],   False),
    (EXOWIN9X,    ["eXoWin9x 1994-1996 ReadMe.txt"],        True),
    (EXOWIN9X,    ["eXoWin9x 1994-1996 Manual.pdf"],        True),
    (EXOWIN9X,    ["Setup eXoWin9x.bat"],                   False),
    (EXOWIN9X,    ["eXoMerge.bat"],                         False),

    # ── eXoDREAMM ──
    (EXODREAMM,   ["Content", "XODREAMMMetadata.zip"],      True),
    (EXODREAMM,   ["Content", "!DREAMMmetadata.zip"],       True),
    (EXODREAMM,   ["Content", "LaunchBox.zip"],             False),
    (EXODREAMM,   ["eXo", "util", "utilDRM.zip"],           True),
    (EXODREAMM,   ["eXo", "util", "unzip.exe"],             False),
    (EXODREAMM,   ["eXo", "eXoDREAMM", "Game (1995).zip"],  False),
    (EXODREAMM,   ["eXoDREAMM ReadMe.txt"],                 True),
    (EXODREAMM,   ["Setup eXoDREAMM.bat"],                  False),

    # ── eXoIF ──
    (EXOIF,       ["Content", "XOIFMetadata.zip"],          True),
    (EXOIF,       ["Content", "!IFmetadata.zip"],           True),
    (EXOIF,       ["Content", "IFBooks.zip"],               True),
    (EXOIF,       ["Content", "IFMagazines.zip"],           True),
    (EXOIF,       ["Content", "IFSoundtracks.zip"],         True),
    (EXOIF,       ["Content", "LaunchBox.zip"],             False),
    (EXOIF,       ["eXo", "util", "utilIF.zip"],            True),
    (EXOIF,       ["eXo", "util", "unzip.exe"],             False),
    (EXOIF,       ["eXo", "eXoIF", "Game (1995).zip"],      False),
    (EXOIF,       ["eXoIF ReadMe.txt"],                     True),
    (EXOIF,       ["Setup eXoIF.bat"],                      False),
    (EXOIF,       ["eXoMerge.bat"],                         False),
]


class TestRepresentativePaths:
    """is_lite_file on a representative set of paths for each collection."""

    @pytest.mark.parametrize(
        "collection,parts,expected",
        REPRESENTATIVE_CASES,
        ids=lambda v: (v.config.id if hasattr(v, "config") else str(v))
        if isinstance(v, list) else str(v),
    )
    def test_is_lite_file(self, collection, parts, expected):
        assert collection.is_lite_file(parts) is expected


# ── default_is_lite parameterized exclusions ─────────────────────────────────

class TestDefaultIsLiteExclusions:
    """default_is_lite honors per-collection exclude_dirs / exclude_files."""

    def test_default_excludes_game_data(self):
        assert default_is_lite(["Content", "GameData", "x.zip"]) is False

    def test_default_excludes_dependencies(self):
        assert default_is_lite(["Content", "Dependencies", "vc.exe"]) is False

    def test_default_excludes_launchbox(self):
        assert default_is_lite(["Content", "LaunchBox.zip"]) is False

    def test_custom_exclude_dir(self):
        dirs = frozenset({"GameData", "Roms"})
        assert default_is_lite(["Content", "Roms", "x.zip"], dirs) is False
        assert default_is_lite(["Content", "GameData", "x.zip"], dirs) is False
        assert default_is_lite(["Content", "Other.zip"], dirs) is True

    def test_custom_exclude_file(self):
        files = frozenset({"LaunchBox.zip", "Roms.zip"})
        assert default_is_lite(["Content", "Roms.zip"], frozenset(), files) is False
        assert default_is_lite(["Content", "LaunchBox.zip"], frozenset(), files) is False
        assert default_is_lite(["Content", "Books.zip"], frozenset(), files) is True

    def test_empty_exclusions(self):
        # No exclusions: even LaunchBox.zip and GameData/ would be Lite
        # (GameData/ has a dot? no — "GameData" has no dot, so it's excluded
        # by the placeholder check, not the exclusion set).
        assert default_is_lite(["Content", "LaunchBox.zip"], frozenset(), frozenset()) is True
        assert default_is_lite(["Content", "GameData"], frozenset(), frozenset()) is False  # no dot
        assert default_is_lite(["Content", "Books.zip"], frozenset(), frozenset()) is True

    def test_bat_exe_always_excluded(self):
        dirs = frozenset()
        files = frozenset()
        assert default_is_lite(["setup.bat"], dirs, files) is False
        assert default_is_lite(["Content", "foo.exe"], dirs, files) is False
        assert default_is_lite(["eXo", "util", "unzip.exe"], dirs, files) is False


# ── select_lite / lite_size with real torrents ───────────────────────────────

class TestSelectLiteWithRealTorrents:
    """select_lite index sets against the real torrent files (when present)."""

    def test_exodous_select_lite(self):
        info = _parse_or_embed(
            "eXoDOS",
            [
                ("Content/XODOSMetadata.zip", 5_287_622_262),
                ("Content/!DOSmetadata.zip", 15_709_268),
                ("Content/LaunchBox.zip", 616_445_958),
                ("eXo/util/util.zip", 626_709_409),
                ("eXo/util/unzip.exe", 242_688),
                ("eXo/eXoDOS/Dune (1992).zip", 5_000_000),
                ("eXoDOS Catalog.pdf", 2_173_730),
                ("eXoDOS Manual.pdf", 5_791_275),
                ("eXoDOS ReadMe.txt", 26_714),
                ("Setup eXoDOS.bat", 26_000),
            ],
        )
        lite = info.select_lite(EXODOS)
        # Lite: XODOSMetadata(1), !DOSmetadata(2), util.zip(4),
        #       Catalog.pdf(7), Manual.pdf(8), ReadMe.txt(9)
        assert set(lite) == {1, 2, 4, 7, 8, 9}

    def test_exoif_select_lite(self):
        info = _parse_or_embed(
            "eXoIF",
            [
                ("Content/IFMagazines.zip", 8_454_342_544),
                ("eXoMerge.bat", 3_258),
                ("Setup eXoIF.bat", 22_932),
                ("Content/!IFmetadata.zip", 4_333_428_412),
                ("Content/IFBooks.zip", 3_019_755_779),
                ("eXoIF ReadMe.txt", 77_779),
                ("Content/IFSoundtracks.zip", 4_369_922_763),
                ("Content/LaunchBox.zip", 639_633_653),
                ("Content/XOIFMetadata.zip", 5_514_187_561),
                ("eXo/util/unzip.exe", 242_688),
                ("eXo/util/utilIF.zip", 1_739_056_414),
                ("eXo/eXoIF/Game (1995).zip", 5_000_000),
            ],
        )
        lite = info.select_lite(EXOIF)
        # Lite: IFMagazines(1), !IFmetadata(4), IFBooks(5), ReadMe(6),
        #       IFSoundtracks(7), XOIFMetadata(9), utilIF(11)
        assert set(lite) == {1, 4, 5, 6, 7, 9, 11}

    def test_exowin9x_select_lite(self):
        info = _parse_or_embed(
            "eXoWin9x",
            [
                ("Content/!Win9Xmetadata.zip", 8_390_235_386),
                ("eXoWin9x 1994-1996 Manual.pdf", 27_090_262),
                ("eXoWin9x 1994-1996 ReadMe.txt", 30_414),
                ("Setup eXoWin9x.bat", 23_895),
                ("eXoMerge.bat", 3_523),
                ("Content/LaunchBox.zip", 797_771_765),
                ("Content/XOWin9xMetadata.zip", 4_589_061_615),
                ("eXo/util/unzip.exe", 242_688),
                ("eXo/util/utilWin9x.zip", 2_539_697_937),
                ("eXo/eXoWin9x/Game (1995).zip", 5_000_000),
            ],
        )
        lite = info.select_lite(EXOWIN9X)
        # Lite: !Win9Xmetadata(1), Manual.pdf(2), ReadMe.txt(3),
        #       XOWin9xMetadata(7), utilWin9x(9)
        assert set(lite) == {1, 2, 3, 7, 9}

    def test_lite_size_with_collection(self):
        info = TorrentInfo(name="test", files=[
            TorrentFile(1, "Content/XOIFMetadata.zip", 1000),
            TorrentFile(2, "Content/LaunchBox.zip", 5000),
            TorrentFile(3, "eXo/util/utilIF.zip", 2000),
            TorrentFile(4, "eXoIF ReadMe.txt", 100),
        ])
        # Lite: XOIFMetadata(1000) + utilIF(2000) + ReadMe(100) = 3100
        assert info.lite_size(EXOIF) == 3100

    def test_select_lite_empty_torrent(self):
        info = TorrentInfo(name="empty", files=[])
        assert info.select_lite(EXOIF) == []
        assert info.lite_size(EXOIF) == 0


# ── cross-collection consistency: all 7 use the same generic rule ────────────

class TestAllCollectionsUseGenericRule:
    """All 7 collections currently share the generic Lite rule.

    This test pins that fact: if a collection diverges (custom exclusions),
    this test will fail and need updating.
    """

    def test_all_collections_match_default(self):
        from core.collections import ALL_PROJECTS
        for col in ALL_PROJECTS:
            for parts, expected in [
                (["Content", "XOMeta.zip"], True),
                (["Content", "LaunchBox.zip"], False),
                (["Content", "GameData", "x.zip"], False),
                (["Content", "Dependencies", "x.exe"], False),
                (["eXo", "util", "util.zip"], True),
                (["eXo", "util", "unzip.exe"], False),
                (["eXo", "eXo", "Game.zip"], False),
                (["ReadMe.txt"], True),
                (["setup.bat"], False),
                (["catalog.pdf"], True),
            ]:
                assert col.is_lite_file(parts) is expected, (
                    f"{col.config.id}: {parts} → {col.is_lite_file(parts)}, expected {expected}"
                )
