"""Tests for core.collections.exowin3x — delegation repair (FIX-2).

eXoWin3x shares the DOSBox argv builder with eXoDOS.  Previously it delegated
to eXoDOS.build_launch_argv, whose private helpers were called via ``self.``
and ``Collection.__getattr__`` proxied missing attrs to ``self.config``
(ProjectConfig) — so ``eXoWin3x().build_launch_argv(...)`` raised AttributeError.
The builder now lives in a shared DOSBoxMixin both collections use.
"""

from __future__ import annotations

import os
import sys

import pytest

from core.collections.exowin3x import eXoWin3x
from core.game_library import Game


def _win3x_game(gamename: str = "G1 (1993)") -> Game:
    return Game(
        id="g1",
        title="G1",
        sort_title="G1",
        app_path="eXo\\eXoWin3x\\!win3x\\g1\\G1 (1993).bat",
        root_folder="eXo\\eXoWin3x\\!win3x\\g1",
        platform="Windows 3x",
        genre="",
        developer="",
        publisher="",
        release_year=1993,
        rating="",
        community_rating=0.0,
        notes="",
        series="",
        play_mode="",
        max_players=1,
        source="",
        game_dir="g1",
        gamename=gamename,
    )


def _make_win3x_gamedir(root) -> str:
    path = os.path.join(root, "eXo", "eXoWin3x", "!win3x", "g1")
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, "dosbox.conf"), "w") as f:
        f.write("[sdl]\n")
    return path


class TestWin3xBuildLaunchArgv:
    """eXoWin3x().build_launch_argv returns a valid argv, no AttributeError."""

    def test_returns_valid_argv(self, tmp_path):
        root = str(tmp_path)
        _make_win3x_gamedir(root)
        argv, err = eXoWin3x().build_launch_argv(root, _win3x_game(), {}, launch_variant=None)
        assert err == ""
        assert argv is not None
        assert argv[0] == "dosbox-staging"
        assert argv[-1] == "-noconsole"

    def test_global_conf_resolves_from_win3x_root(self, tmp_path, monkeypatch):
        # eXoWin3x ships its options_macos.conf in eXo/util/ (the patch later
        # moves it to eXo/emulators/dosbox/).  Path resolution must stay
        # relative to the Win3x root, never to a fixed collection.
        monkeypatch.setattr(sys, "platform", "darwin", raising=False)
        root = str(tmp_path)
        _make_win3x_gamedir(root)
        util_conf = os.path.join(root, "eXo", "util", "options_macos.conf")
        os.makedirs(os.path.dirname(util_conf))
        open(util_conf, "w").close()
        argv, err = eXoWin3x().build_launch_argv(root, _win3x_game(), {}, launch_variant=None)
        assert err == ""
        assert util_conf in argv
        assert argv[argv.index(util_conf) - 1] == "-conf"
        assert argv.count("-conf") == 2

    def test_per_game_conf_in_gamedir(self, tmp_path):
        root = str(tmp_path)
        gamedir = _make_win3x_gamedir(root)
        argv, err = eXoWin3x().build_launch_argv(root, _win3x_game(), {}, launch_variant=None)
        assert err == ""
        assert os.path.join(gamedir, "dosbox.conf") in argv

    def test_missing_gamedir_returns_error(self, tmp_path):
        root = str(tmp_path)
        argv, err = eXoWin3x().build_launch_argv(root, _win3x_game(), {}, launch_variant=None)
        assert argv is None
        assert "Game scripts folder not found" in err

    def test_override_command_from_win3x_root(self, tmp_path):
        root = str(tmp_path)
        _make_win3x_gamedir(root)
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util)
        fake_bin = tmp_path / "w3x-bin"
        fake_bin.write_text("#!/bin/sh\n")
        os.chmod(fake_bin, 0o755)
        with open(os.path.join(util, "dosbox_macos.txt"), "w") as f:
            f.write(f"G1 (1993):{fake_bin}\n")
        argv, err = eXoWin3x().build_launch_argv(root, _win3x_game(), {}, launch_variant=None)
        assert err == ""
        assert argv[0] == str(fake_bin)

    def test_no_attribute_error(self, tmp_path):
        root = str(tmp_path)
        _make_win3x_gamedir(root)
        # The exact regression from FIX-1: delegation into eXoDOS private
        # helpers raised AttributeError because __getattr__ proxied to config.
        try:
            argv, err = eXoWin3x().build_launch_argv(root, _win3x_game(), {}, launch_variant=None)
        except AttributeError as exc:
            pytest.fail(f"AttributeError leaked: {exc}")
        assert err == ""
