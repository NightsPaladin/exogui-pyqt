"""Tests for core.collections.exoscummvm — single-binary launch (FIX-3)."""

from __future__ import annotations

import os

from core.collections.exoscummvm import eXoScummVM
from core.game_library import Game


def _game(gamename: str = "Test Game (1995)", game_dir: str = "testgame") -> Game:
    return Game(
        id="test",
        title="Test Game",
        sort_title="Test Game",
        app_path="eXo\\eXoScummVM\\!ScummVM\\testgame\\Test Game (1995).bat",
        root_folder="eXo\\eXoScummVM\\!ScummVM\\testgame",
        platform="ScummVM",
        genre="",
        developer="",
        publisher="",
        release_year=1995,
        rating="",
        community_rating=0.0,
        notes="",
        series="",
        play_mode="",
        max_players=1,
        source="",
        game_dir=game_dir,
        gamename=gamename,
    )


def _make_gamedir(root, game_dir="testgame", layout="double-nested"):
    gamedata = os.path.join(root, "eXo", "eXoScummVM", game_dir)
    if layout == "double-nested":
        os.makedirs(os.path.join(gamedata, game_dir))
    elif layout == "flat":
        os.makedirs(gamedata)
    return gamedata


def _write_scummvm_txt(root, lines):
    util = os.path.join(root, "eXo", "util")
    os.makedirs(util, exist_ok=True)
    with open(os.path.join(util, "scummvm.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")


class TestSingleBinary:
    """GAP 8: per-game version pins are ignored; one scummvm for all games."""

    def test_pinned_game_uses_single_binary(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        _write_scummvm_txt(root, ["testgame;scumm:gametest;2.5\\scummvm.exe"])
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "/opt/homebrew/bin/scummvm"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/scummvm"
        assert argv[-1] == "scumm:gametest"
        assert not any("2.5" in a for a in argv)

    def test_pinned_svn_game_uses_single_binary(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        _write_scummvm_txt(root, [
            "testgame;scumm:gametest;svn3.0.0git19492\\scummvm.exe"
        ])
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "/opt/homebrew/bin/scummvm"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/scummvm"
        assert not any(a.endswith("scummvm.exe") for a in argv)


class TestVariantFlags:
    """GAP 9: flags ported from launch_svm.bat appear in the argv."""

    def test_stretch_mode_always_present(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        _write_scummvm_txt(root, ["testgame;scumm:gametest;scummvm.exe"])
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "scummvm"}
        )
        assert err == ""
        assert "--stretch-mode=pixel-perfect" in argv

    def test_platform_txt_applies_platform_flag(self, tmp_path):
        root = str(tmp_path)
        gamedata = _make_gamedir(root, layout="flat")
        _write_scummvm_txt(root, ["testgame;scumm:gametest;scummvm.exe"])
        with open(os.path.join(gamedata, "platform.txt"), "w") as f:
            f.write("macintosh\n")
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "scummvm"}
        )
        assert err == ""
        assert "--platform=macintosh" in argv

    def test_video_txt_applies_output_rate(self, tmp_path):
        root = str(tmp_path)
        gamedata = _make_gamedir(root, layout="flat")
        _write_scummvm_txt(root, ["testgame;scumm:gametest;scummvm.exe"])
        with open(os.path.join(gamedata, "video.txt"), "w") as f:
            f.write("22050\n")
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "scummvm"}
        )
        assert err == ""
        assert "--output-rate=22050" in argv

    def test_video_txt_default_rate_omitted(self, tmp_path):
        root = str(tmp_path)
        gamedata = _make_gamedir(root, layout="flat")
        _write_scummvm_txt(root, ["testgame;scumm:gametest;scummvm.exe"])
        with open(os.path.join(gamedata, "video.txt"), "w") as f:
            f.write("44100\n")
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "scummvm"}
        )
        assert err == ""
        assert "--output-rate=44100" not in argv

    def test_flags_read_from_selected_variant(self, tmp_path):
        root = str(tmp_path)
        outer = _make_gamedir(root, layout="flat")
        win = os.path.join(outer, "Test Game (CD Windows)")
        mac = os.path.join(outer, "Test Game (Macintosh)")
        os.makedirs(win)
        os.makedirs(mac)
        _write_scummvm_txt(root, ["testgame;scumm:gametest;scummvm.exe"])
        with open(os.path.join(mac, "platform.txt"), "w") as f:
            f.write("macintosh\n")
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "scummvm"}, variant="Test Game (Macintosh)"
        )
        assert err == ""
        assert "--platform=macintosh" in argv
        assert argv.index("--platform=macintosh") < argv.index("-p")


class TestScummvmIni:
    """The collection's eXo/util/scummvm.ini is always used as --config."""

    def test_config_points_at_collection_ini(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        _write_scummvm_txt(root, ["testgame;scumm:gametest;2.9.0\\scummvm.exe"])
        ini = os.path.join(root, "eXo", "util", "scummvm.ini")
        open(ini, "w").close()
        argv, err = eXoScummVM().build_launch_argv(
            root, _game(), {"scummvm": "scummvm"}
        )
        assert err == ""
        assert f"--config={ini}" in argv
