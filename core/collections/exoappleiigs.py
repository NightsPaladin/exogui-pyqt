"""eXoAppleIIGS collection — Apple IIgs games via GSplus."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from functools import lru_cache

from core.emulator_deps import get_spec
from core.project import _EXOAPPLEIIGS_CONFIG

from ._shared import _map_to_macos
from .base import Collection


@lru_cache(maxsize=1)
def _gsplus_app_binary() -> str:
    """Return the executable inside GSplus.app, or '' when it is not installed.

    The collection ships ROM files only; the emulator is installed manually as
    a .app bundle (GAP 21).  Mirrors the EmulatorSpec.check_app_paths lookup.
    """
    spec = get_spec("gsplus")
    if spec is None:
        return ""
    for raw in spec.check_app_paths:
        app = os.path.expanduser(raw)
        if not os.path.isdir(app):
            continue
        bin_path = os.path.join(app, "Contents", "MacOS", "gsplus")
        if os.path.isfile(bin_path) and os.access(bin_path, os.X_OK):
            return bin_path
    return ""


class eXoAppleIIGS(Collection):  # noqa: N801
    config = _EXOAPPLEIIGS_CONFIG

    @property
    def can_native_launch(self) -> bool:
        return True

    def build_launch_argv(
        self,
        root: str,
        game,
        emulators: dict[str, str],
        variant: str = "",  # noqa: ARG002 — ABC signature parity
        launch_variant=None,  # noqa: ARG002 — ABC signature parity
        **kwargs,  # noqa: ARG002 — ABC signature parity
    ) -> tuple[list[str] | None, str]:
        gamename = game.game_dir
        if not gamename:
            return None, f"Cannot determine game name for '{game.title}'."

        iigs_txt = os.path.join(root, "eXo", "util", "appleIIGS.txt")
        emu_entry = self._parse_iigs_txt(iigs_txt, gamename)

        # Translate the Windows emulator token (e.g. "GSPlus\gsplus.exe", "MAME")
        # to the macOS emulator name via emulator_macos_map.txt.
        macos_emu = "gsplus"  # default when no entry or unknown token
        if emu_entry:
            mapped = _map_to_macos(emu_entry)
            if mapped:
                macos_emu = mapped
            elif emu_entry.upper() == "MAME":
                macos_emu = "mame"  # not in map but literal fallback

        if macos_emu == "mame":
            return self._build_mame_argv(root, gamename, emulators)

        config_src = os.path.join(self.config.abs_scripts(root), gamename, "config.txt")
        if not os.path.isfile(config_src):
            return None, (
                f"config.txt not found:\n{config_src}\n\n"
                "The Lite files may not be installed; try re-downloading the Lite set."
            )

        game_data_dir = os.path.join(self.config.abs_game_data(root), gamename)
        if not os.path.isdir(game_data_dir):
            return None, (
                f"Game data not found:\n{game_data_dir}\n\n"
                "Install the game first via Download & Install."
            )

        rom_path = os.path.join(root, "eXo", "emulators", "GSPlus", "ROM1")

        tmp_config = self._write_gsplus_config(config_src, game_data_dir, rom_path)
        if not tmp_config:
            return None, "Failed to write temporary GSplus config file."

        # GAP 19/21: no prebuilt binary ships in the collection — resolve the
        # installed GSplus.app first, then PATH (gsplus has no brew formula).
        app_bin = _gsplus_app_binary()
        cmd = emulators.get("gsplus") or app_bin or shutil.which("gsplus")
        if not cmd:
            spec = get_spec("gsplus")
            url = spec.download_url if spec else ""
            return None, (
                "GSplus not found.\n\n"
                f"Install GSplus.app (e.g. from {url})\n"
                "or place a gsplus binary on the PATH."
            )
        return [cmd, "-config", tmp_config], ""

    def _build_mame_argv(
        self, root: str, gamename: str, emulators: dict[str, str]
    ) -> tuple[list[str] | None, str]:
        """
        Build the MAME argv for a MAME-flagged title (GAP 20, FIX-7).

        The disk flags (-hard1/-hard2/-flop3) come from the game's
        exception.bat (``SET DISKS=``/``SET DISK1..3=``), mirroring the MAME
        branch of Launch_IIGS.bat.  The global MAME settings from that
        script (``-ramsize 8M``, CFFA2 -sl7 controller, ``-noautosave``)
        are ported; the dropped Windows-only args are documented below.
        """
        exc_path = os.path.join(
            self.config.abs_scripts(root), gamename, "exception.bat"
        )
        if not os.path.isfile(exc_path):
            return None, (
                f"exception.bat not found for '{gamename}':\n{exc_path}\n\n"
                "The Lite files may not be installed; try re-downloading the Lite set."
            )
        try:
            with open(exc_path, errors="replace") as fh:
                exc_lines = fh.readlines()
        except OSError:
            return None, f"Failed to read exception.bat:\n{exc_path}"

        def _set(name: str) -> str:
            pat = re.compile(r"^SET\s+" + name + r"\s*=(.*)$", re.M | re.I)
            m = pat.search("\n".join(exc_lines))
            return m.group(1).strip() if m else ""

        disks = _set("DISKS")
        if disks not in ("1", "2", "3"):
            return None, (
                f"Unsupported DISKS value {disks!r} in exception.bat for '{gamename}'.\n\n"
                "This MAME variant is unavailable on macOS."
            )

        game_data_dir = os.path.join(self.config.abs_game_data(root), gamename)
        flags: list[str] = []
        for i in range(1, int(disks) + 1):
            disk = _set(f"DISK{i}")
            if not disk:
                return None, (
                    f"DISK{i} is not set in exception.bat for '{gamename}'.\n\n"
                    "This MAME variant is unavailable on macOS."
                )
            if not os.path.isfile(os.path.join(game_data_dir, disk)):
                return None, (
                    f"Disk file not found:\n{os.path.join(game_data_dir, disk)}\n\n"
                    "Install the game first via Download & Install."
                )
            opt = "-flop3" if i == 3 else f"-hard{i}"
            flags.extend([opt, os.path.join(game_data_dir, disk)])

        cmd = emulators.get("mame") or shutil.which("mame")
        if not cmd:
            return None, (
                "MAME not found.\n\n"
                "Install MAME (brew install mame)\n"
                "or place a mame binary on the PATH."
            )
        return [
            cmd, "apple2gs",
            # Ported from Launch_IIGS.bat (:mame).  Dropped Windows-only
            # args: -noka (Windows dinput layer), -rp/-inipath/-cfg_directory/
            # -nvram_directory (Windows path overrides), %screen% (-w/-sw/-sh,
            # GUI window sizing), -v, -gameio joy, and -keyboardprovider dinput
            # (Windows keyboard provider; macOS mame uses its native provider).
            # PRINTER=TRUE and SPEED=TRUE (fast\ cfg) never occur in the
            # shipped exception.bat files and remain unimplemented.
            "-sl7", "cffa2",
            "-noautosave",
            "-ramsize", "8M",
            *flags,
        ], ""

    @staticmethod
    def _parse_iigs_txt(path: str, gamename: str) -> str | None:
        """
        Return the emulator token for *gamename* from appleIIGS.txt, or None.

        Format::
            <GameName>:<emulator_path>    e.g. ``GSPlus\\gsplus.exe`` or ``MAME``
        """
        from .base import _iter_text_lines

        if not os.path.isfile(path):
            return None
        for raw in _iter_text_lines(path):
            line = raw.strip().rstrip("\r")
            if not line:
                continue
            idx = line.find(":")
            if idx >= 0 and line[:idx].lower() == gamename.lower():
                return line[idx + 1:]
        return None

    @staticmethod
    def _write_gsplus_config(
        config_src: str, game_data_dir: str, rom_path: str
    ) -> str | None:
        """
        Read the Windows-style GSplus config.txt and write a temp copy with
        Unix absolute paths for ROM and disk images.  Returns the temp file path,
        or None on error.
        """
        try:
            with open(config_src, errors="replace") as fh:
                lines = fh.readlines()
        except OSError:
            return None

        out: list[str] = []
        for raw in lines:
            stripped = raw.rstrip("\r\n")

            # Replace ROM path
            if re.match(r"\s*g_cfg_rom_path\s*=", stripped):
                out.append(f"g_cfg_rom_path = {rom_path}\n")
                continue

            # Replace disk-image paths (s5d1, s6d1, s7d1, s7d2, …)
            m = re.match(r"^(\s*s\d+d\d+\s*=\s*)(.*)$", stripped)
            if m:
                prefix, val = m.group(1), m.group(2).strip()
                if val and not os.path.isabs(val):
                    val = os.path.join(game_data_dir, val.replace("\\", os.sep))
                out.append(f"{prefix}{val}\n")
                continue

            out.append(raw if raw.endswith("\n") else stripped + "\n")

        try:
            fd, tmp = tempfile.mkstemp(suffix=".txt", prefix="exo_gsplus_")
            with os.fdopen(fd, "w") as fh:
                fh.writelines(out)
            return tmp
        except OSError:
            return None
