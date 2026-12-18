"""Tests for core.collections.exodos — macOS path resolution (FIX-1)."""

from __future__ import annotations

import os

import pytest

from core import mt32
from core.collections._shared import _map_to_macos
from core.collections.base import LaunchVariant
from core.collections.exodos import eXoDOS
from core.game_library import Game


def _game(gamename: str = "Test Game (1995)") -> Game:
    return Game(
        id="test",
        title="Test Game",
        sort_title="Test Game",
        app_path="eXo\\eXoDOS\\!dos\\testgame\\Test Game (1995).bat",
        root_folder="eXo\\eXoDOS\\!dos\\testgame",
        platform="MS-DOS",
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
        game_dir="testgame",
        gamename=gamename,
    )


def _make_gamedir(root):
    path = os.path.join(root, "eXo", "eXoDOS", "!dos", "testgame")
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, "dosbox_linux.conf"), "w") as f:
        f.write("[sdl]\n")
    return path


@pytest.fixture
def darwin(monkeypatch):
    monkeypatch.setattr("core.collections.exodos.sys.platform", "darwin")
    return monkeypatch


class TestFindScummvmIni:
    """Dual scummvm.ini lookup: eXo/util/ first, then eXo/emulators/scummvm/."""

    def test_prefers_util_location(self, tmp_path):
        root = str(tmp_path)
        util_ini = os.path.join(root, "eXo", "util", "scummvm.ini")
        emu_ini = os.path.join(root, "eXo", "emulators", "scummvm", "scummvm.ini")
        os.makedirs(os.path.dirname(util_ini))
        os.makedirs(os.path.dirname(emu_ini))
        open(util_ini, "w").close()
        open(emu_ini, "w").close()
        assert eXoDOS._find_scummvm_ini(root) == util_ini

    def test_falls_back_to_emulators_location(self, tmp_path):
        root = str(tmp_path)
        emu_ini = os.path.join(root, "eXo", "emulators", "scummvm", "scummvm.ini")
        os.makedirs(os.path.dirname(emu_ini))
        open(emu_ini, "w").close()
        assert eXoDOS._find_scummvm_ini(root) == emu_ini

    def test_missing_returns_none(self, tmp_path):
        assert eXoDOS._find_scummvm_ini(str(tmp_path)) is None

    def test_argv_uses_emulators_ini_when_util_absent(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        emu_ini = os.path.join(root, "eXo", "emulators", "scummvm", "scummvm.ini")
        os.makedirs(os.path.dirname(emu_ini))
        open(emu_ini, "w").close()
        lv = LaunchVariant(label="ScummVM", engine="scummvm", scummvm_id="testid")
        argv, err = eXoDOS().build_launch_argv(root, _game(), {}, launch_variant=lv)
        assert err == ""
        assert f"--config={emu_ini}" in argv
        assert argv[-1] == "testid"


class TestOptionsMacosConf:
    """Global options_macos.conf is loaded from eXo/emulators/dosbox/ on Mac."""

    def test_global_conf_included_on_darwin(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        conf_dir = os.path.join(root, "eXo", "emulators", "dosbox")
        os.makedirs(conf_dir)
        global_conf = os.path.join(conf_dir, "options_macos.conf")
        open(global_conf, "w").close()
        argv, err = eXoDOS().build_launch_argv(root, _game(), {}, launch_variant=None)
        assert err == ""
        assert argv.count("-conf") == 2
        assert argv[argv.index(global_conf) - 1] == "-conf"

    def test_no_global_conf_when_absent(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        argv, err = eXoDOS().build_launch_argv(root, _game(), {}, launch_variant=None)
        assert err == ""
        assert argv.count("-conf") == 1  # only the per-game conf


class TestMt32Override:
    """MT-32 music: a generated override conf is appended for staging builds.

    Per-game confs target the old DOSBox-X schema, so on a modern
    DOSBox-staging the built-in MT-32 never engages (relative romdir +
    auto mididevice).  build_launch_argv must append a generated override
    conf (absolute romdir + mididevice=mt32) as the final -conf.
    """

    def test_staging_appends_mt32_conf_when_roms_present(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        roms = os.path.join(root, "eXo", "mt32")
        os.makedirs(roms)
        open(os.path.join(roms, "MT32_CONTROL.ROM"), "w").close()
        # Point the generated conf at a tmp location so it doesn't touch the
        # real app data dir.
        data_dir = tmp_path / "appdata"
        monkeypatch.setattr(mt32, "_app_data_dir", lambda: str(data_dir))
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-staging": "/opt/dosbox-staging"}, launch_variant=None
        )
        assert err == ""
        # game conf + mt32 override conf (no global options_macos.conf here)
        assert argv.count("-conf") == 2
        # trailing flags unchanged
        assert argv[-2:] == ["-nomenu", "-noconsole"]
        # the mt32 conf is the last -conf, immediately before -nomenu
        assert argv[-4] == "-conf"
        mt32_conf = argv[-3]
        assert mt32_conf.startswith(str(data_dir))
        with open(mt32_conf) as f:
            content = f.read()
        assert "mididevice = mt32" in content
        assert f"romdir = {os.path.abspath(roms)}" in content

    def test_game_romdir_rev0_is_honoured(self, tmp_path, monkeypatch):
        """A game pinned to ./mt32/rev0 keeps that ROM set, not the default."""
        root = str(tmp_path)
        gamedir = _make_gamedir(root)
        # Base + rev0 ROM sets, each with a marker file.
        base = os.path.join(root, "eXo", "mt32")
        rev0 = os.path.join(base, "rev0")
        os.makedirs(rev0)
        open(os.path.join(base, "MT32_CONTROL.ROM"), "w").close()
        open(os.path.join(rev0, "MT32_CONTROL.ROM"), "w").close()
        # The game conf pins romdir to rev0 (staging-style [mt32] section).
        with open(os.path.join(gamedir, "dosbox_linux.conf"), "w") as f:
            f.write("[sdl]\n[midi]\nmididevice=auto\n[mt32]\nromdir=./mt32/rev0\n")
        data_dir = tmp_path / "appdata"
        monkeypatch.setattr(mt32, "_app_data_dir", lambda: str(data_dir))
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-staging": "/opt/dosbox-staging"}, launch_variant=None
        )
        assert err == ""
        mt32_conf = argv[-3]
        with open(mt32_conf) as f:
            content = f.read()
        # The override points at the game's rev0 ROMs, NOT the base default.
        # Anchor with a trailing newline so the base path (a prefix of rev0)
        # does not satisfy the negative check.
        assert f"romdir = {os.path.abspath(rev0)}\n" in content
        assert f"romdir = {os.path.abspath(base)}\n" not in content

    def test_game_romdir_flat_style_is_honoured(self, tmp_path, monkeypatch):
        """A flat mt32.romdir=./mt32 (DOSBox-X style) resolves to the base dir."""
        root = str(tmp_path)
        gamedir = _make_gamedir(root)
        base = os.path.join(root, "eXo", "mt32")
        os.makedirs(base)
        open(os.path.join(base, "MT32_CONTROL.ROM"), "w").close()
        with open(os.path.join(gamedir, "dosbox_linux.conf"), "w") as f:
            f.write("[sdl]\nmt32.romdir=./mt32\n")
        data_dir = tmp_path / "appdata"
        monkeypatch.setattr(mt32, "_app_data_dir", lambda: str(data_dir))
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-staging": "/opt/dosbox-staging"}, launch_variant=None
        )
        assert err == ""
        mt32_conf = argv[-3]
        with open(mt32_conf) as f:
            content = f.read()
        assert f"romdir = {os.path.abspath(base)}" in content

    def test_windows_style_romdir_resolves(self, tmp_path, monkeypatch):
        """A Windows-style .\\mt32\\rev0 romdir still resolves on macOS."""
        root = str(tmp_path)
        gamedir = _make_gamedir(root)
        base = os.path.join(root, "eXo", "mt32")
        rev0 = os.path.join(base, "rev0")
        os.makedirs(rev0)
        open(os.path.join(base, "MT32_CONTROL.ROM"), "w").close()
        open(os.path.join(rev0, "MT32_CONTROL.ROM"), "w").close()
        with open(os.path.join(gamedir, "dosbox_linux.conf"), "w") as f:
            f.write("[mt32]\nmt32.romdir=\\.\\mt32\\rev0\n")
        data_dir = tmp_path / "appdata"
        monkeypatch.setattr(mt32, "_app_data_dir", lambda: str(data_dir))
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-staging": "/opt/dosbox-staging"}, launch_variant=None
        )
        assert err == ""
        mt32_conf = argv[-3]
        with open(mt32_conf) as f:
            content = f.read()
        assert f"romdir = {os.path.abspath(rev0)}" in content

    def test_non_staging_gets_no_mt32_conf(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)
        roms = os.path.join(root, "eXo", "mt32")
        os.makedirs(roms)
        open(os.path.join(roms, "MT32_CONTROL.ROM"), "w").close()
        # Force the game to resolve to a non-staging build (dosbox-x) via the
        # per-game macOS override file, so _is_dosbox_staging() sees dosbox-x.
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util)
        with open(os.path.join(util, "dosbox_macos.txt"), "w") as f:
            f.write("Test Game (1995):dosbox-x\n")
        data_dir = tmp_path / "appdata"
        monkeypatch.setattr(mt32, "_app_data_dir", lambda: str(data_dir))
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-x": "/opt/dosbox-x"}, launch_variant=None
        )
        assert err == ""
        assert argv[0] == "/opt/dosbox-x"  # confirms it resolved to dosbox-x
        assert argv.count("-conf") == 1  # only the per-game conf

    def test_no_roms_gets_no_mt32_conf(self, tmp_path, monkeypatch):
        root = str(tmp_path)
        _make_gamedir(root)  # no eXo/mt32 dir created
        data_dir = tmp_path / "appdata"
        monkeypatch.setattr(mt32, "_app_data_dir", lambda: str(data_dir))
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-staging": "/opt/dosbox-staging"}, launch_variant=None
        )
        assert err == ""
        assert argv.count("-conf") == 1  # ROMs absent → override skipped

    def test_is_dosbox_staging(self):
        assert mt32._is_dosbox_staging("/opt/homebrew/bin/dosbox-staging") is True
        assert mt32._is_dosbox_staging("/usr/local/bin/dosbox-staging") is True
        assert mt32._is_dosbox_staging("/opt/dosbox-x") is False
        assert mt32._is_dosbox_staging("/opt/DOSBox.exe") is False


class TestDosboxMacosOverrideFile:
    """eXo/util/dosbox_macos.txt per-game override (empty file = translated map)."""

    def test_override_command_used(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util)
        with open(os.path.join(util, "dosbox_macos.txt"), "w") as f:
            f.write("Test Game (1995):dosbox-staging\n")
        argv, err = eXoDOS().build_launch_argv(
            root, _game(), {"dosbox-staging": "/custom/dosbox-bin"}, launch_variant=None
        )
        assert err == ""
        assert argv[0] == "/custom/dosbox-bin"


class TestExowin3xDelegation:
    """eXoWin3x delegation: per-root lookups stay collection-root-relative."""

    def test_dosbox_macos_txt_read_from_delegating_root(self, tmp_path):
        root = str(tmp_path)
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util)
        # _resolve_dosbox_cmd reads eXo/util/dosbox_macos.txt relative to the
        # *root* argument — the delegating collection's root, not eXoDOS's.
        fake_bin = tmp_path / "dosbox-bin"
        fake_bin.write_text("#!/bin/sh\n")
        os.chmod(fake_bin, 0o755)
        with open(os.path.join(util, "dosbox_macos.txt"), "w") as f:
            f.write(f"G1 (1993):{fake_bin}\n")
        g = _game(gamename="G1 (1993)")
        g.game_dir = "g1"
        # _resolve_dosbox_cmd is a plain instance method (self not proxied),
        # so it can run with a non-eXoDOS self — the exact delegation pattern
        # used by eXoWin3x.build_launch_argv.
        inst = object.__new__(eXoDOS)
        cmd = eXoDOS._resolve_dosbox_cmd(inst, root, g, {})
        assert cmd == str(fake_bin)

    def test_scummvm_ini_falls_back_to_delegating_root(self, tmp_path):
        root = str(tmp_path)
        emu_ini = os.path.join(root, "eXo", "emulators", "scummvm", "scummvm.ini")
        os.makedirs(os.path.dirname(emu_ini))
        open(emu_ini, "w").close()
        assert eXoDOS._find_scummvm_ini(root) == emu_ini


class TestUnavailableEmulator:
    """Games mapped to 'unavailable' in emulator_macos_map.txt fail clearly."""

    def test_86box_linux_cmd_returns_none(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util)
        with open(os.path.join(util, "dosbox_linux.txt"), "w") as f:
            f.write("Test Game (1995):../../../emulators/86Box/86Box-Linux-x86_64-b6130.AppImage\n")
        cmd = eXoDOS()._resolve_dosbox_cmd(root, _game(), {})
        assert cmd is None

    def test_86box_launch_fails_with_error(self, tmp_path):
        root = str(tmp_path)
        _make_gamedir(root)
        util = os.path.join(root, "eXo", "util")
        os.makedirs(util)
        with open(os.path.join(util, "dosbox_linux.txt"), "w") as f:
            f.write("Test Game (1995):emulators/86Box/86Box-Linux-x86_64-b6130.AppImage\n")
        argv, err = eXoDOS().build_launch_argv(root, _game(), {}, launch_variant=None)
        assert argv is None
        assert "unavailable on macOS" in err

    def test_map_entry_is_unavailable(self):
        for cmd in (
            "../../../emulators/86Box/86Box-Linux-x86_64-b6130.AppImage",
            "emulators/86Box/86Box-Linux-x86_64-b6130.AppImage",
        ):
            assert _map_to_macos(cmd) is None
