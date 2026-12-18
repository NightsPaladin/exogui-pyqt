"""Tests for core.collections.exoappleiigs — GSplus.app wiring (FIX-6)."""

from __future__ import annotations

import os

import pytest

from core.collections import exoappleiigs
from core.collections.exoappleiigs import eXoAppleIIGS
from core.game_library import Game


def _game(gamename: str = "Test Game (1995)", game_dir: str = "testgame") -> Game:
    return Game(
        id="test",
        title="Test Game",
        sort_title="Test Game",
        app_path="",
        root_folder="eXo\\eXoAppleIIGS\\!appleiigs\\testgame",
        platform="Apple IIGS",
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


def _make_gamedir(root, gamename="testgame", disks=("Game.2mg",)):
    """Create a game dir with an exception.bat carrying the given disk settings."""
    gamedata = os.path.join(root, "eXo", "eXoAppleIIGS", gamename)
    os.makedirs(gamedata)
    scripts = os.path.join(root, "eXo", "eXoAppleIIGS", "!appleiigs", gamename)
    os.makedirs(scripts)
    lines = [f"SET DISKS={len(disks)}\n"]
    for i, disk in enumerate(disks, start=1):
        lines.append(f"SET DISK{i}={disk}\n")
    with open(os.path.join(scripts, "exception.bat"), "w") as f:
        f.writelines(lines)
    for disk in disks:
        with open(os.path.join(gamedata, disk), "w"):
            pass
    with open(os.path.join(scripts, "config.txt"), "w") as f:
        f.write("g_cfg_rom_path = C:\\eXo\\emulators\\GSPlus\\ROM1\n")
        f.write("s5d1 = game.dsk\n")
    return gamedata


def _make_iigs_txt(root, gamename="testgame", emu="MAME"):
    util = os.path.join(root, "eXo", "util")
    os.makedirs(util, exist_ok=True)
    with open(os.path.join(util, "appleIIGS.txt"), "w") as f:
        f.write(f"{gamename}:{emu}\n")


@pytest.fixture(autouse=True)
def _reset_app_binary_cache():
    exoappleiigs._gsplus_app_binary.cache_clear()
    yield
    exoappleiigs._gsplus_app_binary.cache_clear()


def _fake_app(tmp_path, name="GSplus.app"):
    """Create a minimal .app bundle at <tmp>/<name> with a fake gsplus binary."""
    app = tmp_path / name
    macos_dir = app / "Contents" / "MacOS"
    macos_dir.mkdir(parents=True)
    binary = macos_dir / "gsplus"
    binary.touch()
    os.chmod(binary, 0o755)
    return str(app)


def _patch_spec_paths(monkeypatch, app_path):
    from core.emulator_deps import get_spec

    spec = get_spec("gsplus")
    monkeypatch.setattr(
        spec, "check_app_paths", [app_path, os.path.expanduser("~/Applications/GSplus.app")]
    )


class TestGsplusAppBinary:
    """GAP 19: GSplus.app is checked for a bundled binary."""

    def test_resolves_inner_binary_when_app_installed(self, tmp_path, monkeypatch):
        app = _fake_app(tmp_path)
        _patch_spec_paths(monkeypatch, app)
        assert exoappleiigs._gsplus_app_binary() == os.path.join(app, "Contents", "MacOS", "gsplus")

    def test_empty_when_app_not_installed(self, monkeypatch):
        _patch_spec_paths(monkeypatch, "/nonexistent/GSplus.app")
        assert exoappleiigs._gsplus_app_binary() == ""


class TestBuildLaunchArgv:
    def test_argv_uses_app_binary_when_app_installed(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        app = _fake_app(tmp_path)
        _patch_spec_paths(monkeypatch, app)
        argv, err = eXoAppleIIGS().build_launch_argv(root, _game(), {})
        assert err == ""
        assert argv[0] == os.path.join(app, "Contents", "MacOS", "gsplus")
        assert argv[1] == "-config"
        assert os.path.isfile(argv[2])

    def test_argv_falls_back_to_path_gsplus(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        _patch_spec_paths(monkeypatch, "/nonexistent/GSplus.app")
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"gsplus": "/usr/local/bin/gsplus"}
        )
        assert err == ""
        assert argv[0] == "/usr/local/bin/gsplus"
        assert argv[1] == "-config"

    def test_argv_prefers_emulators_dict_over_app(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        app = _fake_app(tmp_path)
        _patch_spec_paths(monkeypatch, app)
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"gsplus": "/opt/homebrew/bin/gsplus"}
        )
        assert err == ""
        assert argv[0] == "/opt/homebrew/bin/gsplus"

    def test_missing_emulator_error_mentions_gsplus_app(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        _patch_spec_paths(monkeypatch, "/nonexistent/GSplus.app")
        monkeypatch.setattr("shutil.which", lambda _name: None)
        argv, err = eXoAppleIIGS().build_launch_argv(root, _game(), {})
        assert argv is None
        assert "GSplus.app" in err
        assert "gsplus" in err.lower()

    def test_config_rewrite_still_applies(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        _patch_spec_paths(monkeypatch, "/nonexistent/GSplus.app")
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"gsplus": "/usr/local/bin/gsplus"}
        )
        assert err == ""
        with open(argv[2]) as f:
            content = f.read()
        rom_path = os.path.join(root, "eXo", "emulators", "GSPlus", "ROM1")
        assert f"g_cfg_rom_path = {rom_path}" in content
        game_data = os.path.join(root, "eXo", "eXoAppleIIGS", "testgame")
        assert f"s5d1 = {os.path.join(game_data, 'game.dsk')}" in content


class TestMameArgv:
    """GAP 20 / FIX-7: MAME-flagged titles launch via `mame apple2gs ...`."""

    def test_single_disk_game_argv(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        _make_iigs_txt(root)
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"mame": "/opt/homebrew/bin/mame"}
        )
        assert err == ""
        gamedata = os.path.join(root, "eXo", "eXoAppleIIGS", "testgame")
        assert argv == [
            "/opt/homebrew/bin/mame",
            "apple2gs",
            "-sl7", "cffa2",
            "-noautosave",
            "-ramsize", "8M",
            "-hard1", os.path.join(gamedata, "Game.2mg"),
        ]

    def test_two_disk_game_argv(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root, disks=("Game1.2mg", "Game2.2mg"))
        _make_iigs_txt(root)
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"mame": "/opt/homebrew/bin/mame"}
        )
        assert err == ""
        gamedata = os.path.join(root, "eXo", "eXoAppleIIGS", "testgame")
        assert argv == [
            "/opt/homebrew/bin/mame",
            "apple2gs",
            "-sl7", "cffa2",
            "-noautosave",
            "-ramsize", "8M",
            "-hard1", os.path.join(gamedata, "Game1.2mg"),
            "-hard2", os.path.join(gamedata, "Game2.2mg"),
        ]

    def test_three_disk_game_uses_flop3(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(
            root, disks=("disk1.2mg", "disk3.2mg", "disk2.2mg")
        )
        _make_iigs_txt(root)
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"mame": "/opt/homebrew/bin/mame"}
        )
        assert err == ""
        gamedata = os.path.join(root, "eXo", "eXoAppleIIGS", "testgame")
        assert argv[-6:] == [
            "-hard1", os.path.join(gamedata, "disk1.2mg"),
            "-hard2", os.path.join(gamedata, "disk3.2mg"),
            "-flop3", os.path.join(gamedata, "disk2.2mg"),
        ]

    def test_falls_back_to_path_mame(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        _make_iigs_txt(root)
        mame = tmp_path / "bin" / "mame"
        mame.parent.mkdir()
        mame.write_text("")
        os.chmod(mame, 0o755)
        monkeypatch.setenv("PATH", str(mame.parent))
        argv, err = eXoAppleIIGS().build_launch_argv(root, _game(), {})
        assert err == ""
        assert argv[0] == str(mame)
        assert argv[1] == "apple2gs"

    def test_missing_mame_error(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        _make_iigs_txt(root)
        monkeypatch.setattr("shutil.which", lambda _name: None)
        argv, err = eXoAppleIIGS().build_launch_argv(root, _game(), {})
        assert argv is None
        assert "MAME" in err
        assert "brew install mame" in err

    def test_unsupported_disks_value_unavailable(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        scripts = os.path.join(
            root, "eXo", "eXoAppleIIGS", "!appleiigs", "testgame"
        )
        with open(os.path.join(scripts, "exception.bat"), "w") as f:
            f.write("SET DISKS=0\nSET DISK1=Game.2mg\n")
        _make_iigs_txt(root)
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"mame": "/opt/homebrew/bin/mame"}
        )
        assert argv is None
        assert "unavailable on macOS" in err

    def test_missing_exception_bat_error(self, tmp_path):
        root = str(tmp_path)
        os.makedirs(
            os.path.join(root, "eXo", "eXoAppleIIGS", "testgame")
        )
        _make_iigs_txt(root)
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"mame": "/opt/homebrew/bin/mame"}
        )
        assert argv is None
        assert "exception.bat not found" in err

    def test_missing_disk_file_error(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        _make_iigs_txt(root)
        os.remove(
            os.path.join(
                root, "eXo", "eXoAppleIIGS", "testgame", "Game.2mg"
            )
        )
        argv, err = eXoAppleIIGS().build_launch_argv(
            root, _game(), {"mame": "/opt/homebrew/bin/mame"}
        )
        assert argv is None
        assert "Disk file not found" in err
        assert "Download & Install" in err
