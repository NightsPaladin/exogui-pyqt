"""Tests for core.collections.exodreamm — native DREAMM launch (FIX-8).

Fixture-based: argv shape is ported verbatim from
eXo/util/launch_drm.bat (``-option <aspect> -option <screen> -run <variant>``),
binary resolution targets the native /Applications/dreamm.app (never wine,
never a .exe).
"""

from __future__ import annotations

import os
import shutil

import core.collections.exodreamm as _exod
from core.collections.exodreamm import _dreamm_app_binary, eXoDREAMM
from core.emulator_deps import get_spec
from core.game_library import Game

_ASPECT = "window/fixaspect=true"
_SCREEN = "window/fullscreen=true"
_GAMENAME = "Full Throttle (1995)"
DREAMM_TXT = (
    "Full Throttle (1995):4.0\\dreamm.exe\n"
    "Star Wars - Episode I Racer (1999):4.0\\dreamm.exe\n"
)


def _game(gamename: str = _GAMENAME) -> Game:
    return Game(
        id="test",
        title="Full Throttle",
        sort_title="Full Throttle",
        app_path="eXo\\eXoDREAMM\\!DREAMM\\Full Throttle (1995)\\Full Throttle (1995).bat",
        root_folder="eXo\\eXoDREAMM\\!DREAMM\\testgame",
        platform="DREAMM",
        genre="",
        developer="LucasArts",
        publisher="",
        release_year=1995,
        rating="",
        community_rating=0.0,
        notes="",
        series="",
        play_mode="",
        max_players=1,
        source="",
        game_dir=gamename,
        gamename=gamename,
    )


def _gamedata(root: str, gamename: str = _GAMENAME) -> str:
    return os.path.join(root, "eXo", "eXoDREAMM", gamename)


def _make_gamedata(root: str, gamename: str, subdirs: list[str]) -> str:
    gamedata = os.path.join(root, "eXo", "eXoDREAMM", gamename)
    os.makedirs(gamedata, exist_ok=True)
    for sub in subdirs:
        os.makedirs(os.path.join(gamedata, sub), exist_ok=True)
    return gamedata


def _make_dreamm_txt(root: str) -> None:
    util = os.path.join(root, "eXo", "util")
    os.makedirs(util, exist_ok=True)
    with open(os.path.join(util, "dreamm.txt"), "w") as fh:
        fh.write(DREAMM_TXT)


def _build(root: str, gamename: str = _GAMENAME,
           subdirs: list[str] | None = None, **kwargs) -> tuple[list[str] | None, str]:
    """Create the fixture tree (gamedata + dreamm.txt) and call build_launch_argv."""
    if subdirs is not None:
        _make_gamedata(root, gamename, subdirs)
    _make_dreamm_txt(root)
    return eXoDREAMM().build_launch_argv(root, _game(gamename), **kwargs)


class TestNativeLaunch:
    """FIX-8: argv shape per launch_drm.bat, single-variant auto-pick."""

    def test_can_native_launch(self):
        assert eXoDREAMM().can_native_launch is True

    def test_argv_single_variant_auto_pick(self, tmp_path):
        root = str(tmp_path)
        gamedata = _gamedata(root)
        argv, err = _build(root, subdirs=["Floppy"],
                           emulators={"dreamm": "/opt/homebrew/bin/dreamm"})
        assert err == ""
        assert argv == [
            "/opt/homebrew/bin/dreamm",
            "-option", _ASPECT,
            "-option", _SCREEN,
            "-run", os.path.join(gamedata, "Floppy"),
        ]

    def test_argv_flat_data_dir_no_subdirs(self, tmp_path):
        root = str(tmp_path)
        gamedata = _gamedata(root)
        argv, err = _build(root, subdirs=[],
                           emulators={"dreamm": "/opt/homebrew/bin/dreamm"})
        assert err == ""
        assert argv == [
            "/opt/homebrew/bin/dreamm",
            "-option", _ASPECT,
            "-option", _SCREEN,
            "-run", gamedata,
        ]

    def test_argv_variant_override_honored(self, tmp_path):
        root = str(tmp_path)
        gamedata = _make_gamedata(root, _GAMENAME, ["CD", "Floppy"])
        _make_dreamm_txt(root)
        argv, err = eXoDREAMM().build_launch_argv(
            root, _game(), {"dreamm": "/opt/homebrew/bin/dreamm"}, variant="Floppy",
        )
        assert err == ""
        assert argv[-2:] == ["-run", os.path.join(gamedata, "Floppy")]

    def test_app_binary_resolved_from_dreamm_app(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        app = tmp_path / "dreamm.app" / "Contents" / "MacOS"
        app.mkdir(parents=True)
        bin_path = app / "dreamm"
        bin_path.write_text("#!/bin/sh\n")
        os.chmod(bin_path, 0o755)
        monkeypatch.setattr(_exod, "_dreamm_app_binary", lambda: str(bin_path))
        monkeypatch.setattr("shutil.which", lambda _n: None)
        argv, err = _build(root, subdirs=["Floppy"], emulators={})
        assert err == ""
        assert argv[0] == str(bin_path)
        assert str(bin_path) == os.path.join(str(app), "dreamm")

    def test_argv_falls_back_to_path_dreamm(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedata(root, _GAMENAME, ["Floppy"])
        _make_dreamm_txt(root)
        monkeypatch.setattr(_exod, "_dreamm_app_binary", lambda: "")
        monkeypatch.setattr("shutil.which", lambda _n: "/usr/local/bin/dreamm")
        argv, err = eXoDREAMM().build_launch_argv(root, _game(), {})
        assert err == ""
        assert argv[0] == "/usr/local/bin/dreamm"


class TestMultiVariant:
    """Multi-variant games: picker via variant=, otherwise a clear error."""

    def test_multi_variant_requires_picker(self, tmp_path):
        root = str(tmp_path)
        argv, err = _build(
            root, "Star Wars - Episode I Racer (1999)",
            subdirs=["Floppy", "Other Languages", "Win"],
            emulators={"dreamm": "/opt/homebrew/bin/dreamm"},
        )
        assert argv is None
        assert "Multiple game variants" in err
        for name in ("Floppy", "Other Languages", "Win"):
            assert name in err

    def test_dreamm_variants_priority_cd_floppy_rest(self, tmp_path):
        root = str(tmp_path)
        gamename = "Star Wars - Episode I Racer (1999)"
        _make_gamedata(root, gamename,
                       ["Floppy", "Other Languages", "Win", "CD"])
        assert eXoDREAMM().dreamm_variants(root, _game(gamename)) == [
            "CD", "Floppy", "Other Languages", "Win",
        ]

    def test_dreamm_variants_empty_when_single_or_none(self, tmp_path):
        root = str(tmp_path)
        _make_gamedata(root, _GAMENAME, ["Floppy"])
        assert eXoDREAMM().dreamm_variants(root, _game()) == []
        shutil.rmtree(_gamedata(root))
        assert eXoDREAMM().dreamm_variants(root, _game()) == []

    def test_variant_override_missing_dir_errors(self, tmp_path):
        root = str(tmp_path)
        _make_gamedata(root, _GAMENAME, ["Floppy"])
        _make_dreamm_txt(root)
        argv, err = eXoDREAMM().build_launch_argv(
            root, _game(), {"dreamm": "/opt/homebrew/bin/dreamm"}, variant="CD",
        )
        assert argv is None
        assert "Selected variant not found" in err


class TestMissingEmulator:
    """Missing DREAMM: error mentions dreamm.app, never wine/.exe."""

    def test_missing_emulator_error_mentions_dreamm_app(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedata(root, _GAMENAME, ["Floppy"])
        _make_dreamm_txt(root)
        monkeypatch.setattr(_exod, "_dreamm_app_binary", lambda: "")
        monkeypatch.setattr("shutil.which", lambda _n: None)
        argv, err = eXoDREAMM().build_launch_argv(root, _game(), {})
        assert argv is None
        assert "dreamm.app" in err
        assert get_spec("dreamm").download_url in err
        assert "wine" not in err.lower()
        assert ".exe" not in err

    def test_app_paths_include_lowercase_dreamm_app(self):
        spec = get_spec("dreamm")
        assert "/Applications/dreamm.app" in spec.check_app_paths
        assert spec.download_url == "https://dreamm.aarongiles.com/"


class TestDreammTxt:
    """dreamm.txt parsing: membership check only (version pins are Windows-only)."""

    def test_entry_found(self, tmp_path):
        _make_dreamm_txt(str(tmp_path))
        assert eXoDREAMM()._dreamm_txt_has_entry(str(tmp_path), _GAMENAME)
        assert eXoDREAMM()._dreamm_txt_has_entry(
            str(tmp_path), "star wars - episode i racer (1999)"
        )

    def test_entry_missing(self, tmp_path):
        _make_dreamm_txt(str(tmp_path))
        assert not eXoDREAMM()._dreamm_txt_has_entry(
            str(tmp_path), "Not In The Index (1990)"
        )

    def test_missing_file(self, tmp_path):
        assert not eXoDREAMM()._dreamm_txt_has_entry(str(tmp_path), _GAMENAME)

    def test_argv_requires_dreamm_txt_entry(self, tmp_path):
        root = str(tmp_path)
        _make_gamedata(root, _GAMENAME, ["Floppy"])
        argv, err = eXoDREAMM().build_launch_argv(
            root, _game(), {"dreamm": "/opt/homebrew/bin/dreamm"}
        )
        assert argv is None
        assert "dreamm.txt" in err

    def test_version_pin_never_in_argv(self, tmp_path):
        # dreamm.txt says 4.0\dreamm.exe — the version dir is a Windows-only
        # binary pin and must never appear in the Mac argv.
        root = str(tmp_path)
        argv, err = _build(root, subdirs=["Floppy"],
                           emulators={"dreamm": "/opt/homebrew/bin/dreamm"})
        assert err == ""
        assert argv is not None
        assert "4.0" not in argv
        assert not any("dreamm.exe" in a for a in argv)


class TestErrors:
    def test_missing_game_data_dir(self, tmp_path):
        root = str(tmp_path)
        _make_dreamm_txt(root)
        argv, err = eXoDREAMM().build_launch_argv(
            root, _game(), {"dreamm": "/opt/homebrew/bin/dreamm"}
        )
        assert argv is None
        assert "Game data not found" in err
        assert "Download & Install" in err

    def test_empty_game_dir(self, tmp_path):
        argv, err = eXoDREAMM().build_launch_argv(str(tmp_path), _game(gamename=""), {})
        assert argv is None
        assert "Cannot determine game name" in err
