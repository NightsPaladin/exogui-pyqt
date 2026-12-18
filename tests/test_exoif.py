"""Tests for core.collections.exoif — native launch (FIX-4)."""

from __future__ import annotations

import os
import sys

from core.collections.exoif import eXoIF
from core.game_library import Game


def _game(gamename: str = "Test Game (1995)", game_dir: str = "testgame",
          series: str = "") -> Game:
    return Game(
        id="test",
        title="Test Game",
        sort_title="Test Game",
        app_path="eXo\\eXoIF\\!IF\\testgame\\Test Game (1995).bat",
        root_folder="eXo\\eXoIF\\!IF\\testgame",
        platform="Interactive Fiction",
        genre="",
        developer="",
        publisher="",
        release_year=1995,
        rating="",
        community_rating=0.0,
        notes="",
        series=series,
        play_mode="",
        max_players=1,
        source="",
        game_dir=game_dir,
        gamename=gamename,
    )


def _make_platform_dir(root, game_dir="testgame", platform="WinFrotz",
                       files=()):
    """Create <root>/eXo/eXoIF/<game_dir>/<platform>/ with *files* in it.

    *files* is a list of (name, content) tuples; content may be None for
    empty files.
    """
    pdir = os.path.join(root, "eXo", "eXoIF", game_dir, platform)
    os.makedirs(pdir)
    for name, content in files:
        with open(os.path.join(pdir, name), "w") as f:
            if content is not None:
                f.write(content)
    return pdir


class TestInterpreterDispatch:
    """GAP 13: platform subdirectory name → macOS interpreter."""

    def test_winfrotz_maps_to_frotz(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("Dragon.z5", ""), ("launch.file", "Dragon.z5")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "/opt/homebrew/bin/frotz"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/frotz"
        assert argv[1].endswith("Dragon.z5")

    def test_glulxe_maps_to_glulxe(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="Glulxe",
                           files=[("story.ulb", ""), ("launch.file", "story.ulb")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"glulxe": "/opt/homebrew/bin/glulxe"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/glulxe"
        assert argv[1].endswith("story.ulb")

    def test_tads_maps_to_qtads(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="TADS",
                           files=[("story.g", ""), ("launch.file", "story.g")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"qtads": "/opt/homebrew/bin/qtads"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/qtads"
        assert argv[1].endswith("story.g")

    def test_gargoyle_maps_to_gargoyle(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="Gargoyle",
                           files=[("Dragon.blb", ""), ("launch.file", "Dragon.blb")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"gargoyle": "/usr/local/bin/gargoyle"}
        )
        assert err == ""
        assert argv[0] == "/usr/local/bin/gargoyle"
        assert argv[1].endswith("Dragon.blb")

    def test_msdos_maps_to_dosbox(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="MSDOS",
                           files=[("dosbox.conf", "[sdl]\n")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"dosbox-staging": "/opt/homebrew/bin/dosbox-staging"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/dosbox-staging"
        assert "-conf" in argv
        assert argv[argv.index("-conf") + 1].endswith("dosbox.conf")
        assert "-nomenu" in argv and "-noconsole" in argv

    def test_windows9x_maps_to_dosbox(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="Windows9x",
                           files=[("dosbox.conf", "[sdl]\n")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"dosbox-staging": "dosbox-staging"}
        )
        assert err == ""
        assert argv[0] == "dosbox-staging"

    def test_preference_glulxe_over_winfrotz(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("a.z5", ""), ("launch.file", "a.z5")])
        _make_platform_dir(root, platform="Glulxe",
                           files=[("a.ulb", ""), ("launch.file", "a.ulb")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"glulxe": "glulxe", "frotz": "frotz"}
        )
        assert err == ""
        assert argv[0] == "glulxe"

    def test_preference_winfrotz_over_gargoyle(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="Gargoyle",
                           files=[("a.blb", ""), ("launch.file", "a.blb")])
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("a.z5", ""), ("launch.file", "a.z5")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"glulxe": "glulxe", "frotz": "frotz",
                            "gargoyle": "gargoyle"}
        )
        assert err == ""
        assert argv[0] == "frotz"

    def test_variant_selects_platform(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("a.z5", ""), ("launch.file", "a.z5")])
        _make_platform_dir(root, platform="Glulxe",
                           files=[("a.ulb", ""), ("launch.file", "a.ulb")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz", "glulxe": "glulxe"},
            variant="WinFrotz",
        )
        assert err == ""
        assert argv[0] == "frotz"

    def test_variant_not_found_errors(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("a.z5", ""), ("launch.file", "a.z5")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}, variant="HUGO"
        )
        assert argv is None
        assert "HUGO" in err


class TestUnavailable:
    """Games with no Mac-runnable platform dir fail with the standard error."""

    def test_hugo_only_unavailable(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="HUGO",
                           files=[("story.hug", ""), ("launch.file", "story.hug")])
        argv, err = eXoIF().build_launch_argv(root, _game(), {})
        assert argv is None
        assert "unavailable on macOS" in err
        assert "HUGO" in err

    def test_mame_only_unavailable(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="C64",
                           files=[("DISK.d64", ""), ("launch.file", "DISK.d64")])
        argv, err = eXoIF().build_launch_argv(root, _game(), {})
        assert argv is None
        assert "unavailable on macOS" in err


class TestStoryFile:
    """Story file resolution: launch.file first, then extension fallback."""

    def test_launch_file_names_story(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("Dragon.z5", ""), ("launch.file", "Dragon.z5")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert err == ""
        assert argv[1].endswith("Dragon.z5")

    def test_extension_fallback_frotz(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz", files=[("Game.z5", "")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert err == ""
        assert argv[1].endswith("Game.z5")

    def test_extension_fallback_glulxe_ulb_preferred(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="Glulxe",
                           files=[("a.blb", ""), ("a.ulb", "")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"glulxe": "glulxe"}
        )
        assert err == ""
        assert argv[1].endswith("a.ulb")

    def test_extension_fallback_gargoyle(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="Gargoyle", files=[("story.g", "")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"gargoyle": "gargoyle"}
        )
        assert err == ""
        assert argv[1].endswith("story.g")

    def test_no_story_file_errors(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz", files=[("readme.txt", "hi")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert argv is None
        assert "No story file found" in err

    def test_launch_file_missing_target_errors(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("Dragon.z5", ""), ("launch.file", "other.z5")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert argv is None
        assert "No story file found" in err


class TestParamExo:
    """param.exo lines are appended as extra interpreter parameters."""

    def test_param_exo_appended(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("Dragon.z5", ""), ("launch.file", "Dragon.z5"),
                                  ("param.exo", "-d1\n")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert err == ""
        assert argv == ["frotz", argv[1], "-d1"]

    def test_param_exo_blank_lines_ignored(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("Dragon.z5", ""), ("launch.file", "Dragon.z5"),
                                  ("param.exo", "\n  -d2  \n")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert err == ""
        assert argv[-1] == "-d2"

    def test_no_param_exo(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="WinFrotz",
                           files=[("Dragon.z5", ""), ("launch.file", "Dragon.z5")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"frotz": "frotz"}
        )
        assert err == ""
        assert len(argv) == 2


class TestDosboxArgs:
    """MSDOS/Windows9x: game conf + global options conf + nomenu/noconsole."""

    def test_dosbox_x_conf_preferred(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="MSDOS",
                           files=[("dosbox.conf", "[sdl]\n"),
                                  ("dosbox-x.conf", "[sdl]\n")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"dosbox-staging": "dosbox-staging"}
        )
        assert err == ""
        assert argv[argv.index("-conf") + 1].endswith("dosbox.conf")

    def test_global_options_conf_included(self, tmp_path):
        root = os.path.abspath(str(tmp_path))
        _make_platform_dir(root, platform="MSDOS",
                           files=[("dosbox.conf", "[sdl]\n")])
        # Global conf probed at root/eXo/util (three levels above platform dir).
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util, exist_ok=True)
        opt_name = "options_macos.conf" if sys.platform == "darwin" else "options_linux.conf"
        with open(os.path.join(util, opt_name), "w") as f:
            f.write("[sdl]\n")
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"dosbox-staging": "dosbox-staging"}
        )
        assert err == ""
        assert argv.count("-conf") == 2
        assert opt_name in [os.path.basename(a) for a in argv]

    def test_no_dosbox_conf_errors(self, tmp_path):
        root = str(tmp_path)
        _make_platform_dir(root, platform="MSDOS", files=[("game.exe", "")])
        argv, err = eXoIF().build_launch_argv(
            root, _game(), {"dosbox-staging": "dosbox-staging"}
        )
        assert argv is None
        assert "No DOSBox conf found" in err


class TestMisc:
    def test_can_native_launch(self):
        assert eXoIF().can_native_launch is True

    def test_no_game_dir_errors(self, tmp_path):
        argv, err = eXoIF().build_launch_argv(str(tmp_path), _game(game_dir=""), {})
        assert argv is None
        assert "Cannot determine game name" in err

    def test_missing_game_data_errors(self, tmp_path):
        argv, err = eXoIF().build_launch_argv(str(tmp_path), _game(), {})
        assert argv is None
        assert "Game data not found" in err

    def test_no_platform_dirs_errors(self, tmp_path):
        root = str(tmp_path)
        os.makedirs(os.path.join(root, "eXo", "eXoIF", "testgame"))
        argv, err = eXoIF().build_launch_argv(str(tmp_path), _game(), {})
        assert argv is None
        assert "No platform directory" in err


class TestAvailability:
    """Per-game availability: no_mac_emulator when no Mac-runnable variant is installed."""

    def _library(self, tmp_path, games):
        from core.game_library import GameLibrary
        lib = GameLibrary.__new__(GameLibrary)
        lib.root = str(tmp_path)
        lib._collection = eXoIF()
        lib._config = eXoIF.config
        lib.games = games
        return lib

    def test_c64_only_flagged_unavailable(self, tmp_path, monkeypatch):
        import core.emulator_deps as deps
        monkeypatch.setattr(deps, "is_emulator_available", lambda _name: False)
        col = eXoIF()
        lib = self._library(tmp_path, [
            _game(gamename="C64 Only", game_dir="c64only", series="Language: English; Platform: C64"),
        ])
        lib.games[0].emulator = "mame"
        col.resolve_platform_availability(lib)
        assert lib.games[0].no_emulator_note
        assert lib.games[0].emulator == ""

    def test_winfrotz_with_frotz_installed_available(self, tmp_path, monkeypatch):
        import core.emulator_deps as deps
        monkeypatch.setattr(deps, "is_emulator_available", lambda name: name == "frotz")
        col = eXoIF()
        lib = self._library(tmp_path, [
            _game(gamename="WinFrotz Game", game_dir="wf", series="Platform: C64; Platform: WinFrotz"),
        ])
        lib.games[0].emulator = "frotz"
        col.resolve_platform_availability(lib)
        assert lib.games[0].no_emulator_note == ""
        assert lib.games[0].emulator == "frotz"

    def test_no_series_platforms_untouched(self, tmp_path, monkeypatch):
        import core.emulator_deps as deps
        monkeypatch.setattr(deps, "is_emulator_available", lambda _name: False)
        col = eXoIF()
        lib = self._library(tmp_path, [
            _game(gamename="No Series", game_dir="ns", series=""),
        ])
        lib.games[0].emulator = "frotz"
        col.resolve_platform_availability(lib)
        assert lib.games[0].no_emulator_note == ""
        assert lib.games[0].emulator == "frotz"

    def test_winfrotz_no_frotz_flagged(self, tmp_path, monkeypatch):
        import core.emulator_deps as deps
        monkeypatch.setattr(deps, "is_emulator_available", lambda _name: False)
        col = eXoIF()
        lib = self._library(tmp_path, [
            _game(gamename="NoFrotz", game_dir="nf", series="Platform: WinFrotz"),
        ])
        lib.games[0].emulator = "frotz"
        col.resolve_platform_availability(lib)
        assert lib.games[0].no_emulator_note
        assert lib.games[0].emulator == ""
