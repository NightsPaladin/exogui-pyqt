"""eXoScummVM collection — ScummVM adventure games."""

from __future__ import annotations

import os
import shutil

from core.project import _EXOSCUMMVM_CONFIG

from .base import Collection, _list_subdirs


class eXoScummVM(Collection):  # noqa: N801
    config = _EXOSCUMMVM_CONFIG

    @property
    def can_native_launch(self) -> bool:
        return True

    def build_launch_argv(
        self,
        root: str,
        game,
        emulators: dict[str, str],
        variant: str = "",
        launch_variant=None,  # noqa: ARG002 — ABC signature parity
        scaling_mode: str = "",
        **kwargs,  # noqa: ARG002 — ABC signature parity
    ) -> tuple[list[str] | None, str]:
        gamename = game.game_dir
        if not gamename:
            return None, f"Cannot determine game name for '{game.title}'."

        game_data_dir = os.path.join(self.config.abs_game_data(root), gamename)
        if not os.path.isdir(game_data_dir):
            return None, (
                f"Game data not found:\n{game_data_dir}\n\n"
                "Install the game first via Download & Install."
            )
        game_data_dir = self._resolve_scummvm_data_dir(game_data_dir, variant)

        scummvm_txt = os.path.join(root, "eXo", "util", "scummvm.txt")
        gameid = self._parse_scummvm_txt(scummvm_txt, gamename)
        if not gameid:
            return None, (
                f"'{gamename}' not found in scummvm.txt.\n\n"
                "The Lite files may not be installed; try re-downloading the Lite set."
            )

        scummvm_ini = os.path.join(root, "eXo", "util", "scummvm.ini")

        # GAP 8: the 3rd scummvm.txt column pins a per-game Windows build
        # (2.5\scummvm.exe, 2.9.0\scummvm.exe, 2026.1.0\scummvm.exe, svn*).
        # On macOS we deliberately ignore those pins and always launch the
        # single system `scummvm` (emulator settings → PATH → ScummVM.app):
        # the pins exist for Windows quirks and Mac only realistically has
        # one build (brew).  A few quirky games may behave slightly
        # differently; verified manually during the Mac audit.
        cmd = emulators.get("scummvm") or shutil.which("scummvm") or "scummvm"
        argv = [cmd]
        if os.path.isfile(scummvm_ini):
            argv.append(f"--config={scummvm_ini}")
        argv += self._variant_flags(game_data_dir, scaling_mode)
        argv += ["-p", game_data_dir, gameid]
        return argv, ""

    @staticmethod
    def _variant_flags(variant_dir: str, scaling_mode: str = "") -> list[str]:
        """
        Per-variant flags ported from eXo/util/launch_svm.bat (GAP 9).

        launch_svm.bat reads ``platform.txt`` / ``video.txt`` marker files
        from the selected variant directory and builds:
          --platform=<plat>       from platform.txt (first token before ':')
          --stretch-mode=...      user-configurable; defaults to pixel-perfect
          --output-rate=<rate>    from video.txt, only when the game requests
                                   a non-default rate (default: 44100)

        Dropped (not valid on the brew build / GUI-equivalent / Windows-only):
          --no-console   — no such CLI option on the macOS build; the GUI
                           does not open a console anyway
          OPL/sound args (--opl-driver=nuked, -epcjr/-ecms/-emt32,
                          --multi-midi, --extrapath, --soundfont) — the
                          per-game sound.txt/audio.txt markers are consumed
                          by an interactive Windows console menu; the brew
                          build has no single-dash OPL sub-options
          --aspect-ratio   — interactive user choice (.SEL marker), not a
                           per-game default
        """
        flags: list[str] = []

        platform_txt = os.path.join(variant_dir, "platform.txt")
        if os.path.isfile(platform_txt):
            with open(platform_txt, encoding="utf-8", errors="replace") as f:
                first = f.readline().strip()
            plat = first.split(":", 1)[0].strip()
            if plat:
                flags.append(f"--platform={plat}")

        video_txt = os.path.join(variant_dir, "video.txt")
        if os.path.isfile(video_txt):
            with open(video_txt, encoding="utf-8", errors="replace") as f:
                rate = f.readline().strip()
            if rate.isdigit() and rate != "44100":
                flags.append(f"--output-rate={rate}")

        mode = scaling_mode or "pixel-perfect"
        flags.append(f"--stretch-mode={mode}")
        return flags

    @staticmethod
    def _resolve_scummvm_data_dir(game_data_dir: str, variant: str = "") -> str:
        """
        Navigate into the actual ScummVM game data directory.

        Three ZIP layouts exist in eXo ScummVM:

        1. Double-nested  — ``<gamename>/<gamename>/files``
           Single data path; most titles.
        2. Platform-split — ``<gamename>/<Platform Variant>/files``
           Multi-platform titles (e.g. Windows + Macintosh).  *variant* selects
           which platform subdir to use; falls back to Windows when empty.
        3. Flat           — ``<gamename>/files``
           Data lives directly in the outer directory.
        """
        if variant:
            candidate = os.path.join(game_data_dir, variant)
            if os.path.isdir(candidate):
                return candidate

        # Same-name inner dir (double-nested).
        gamename = os.path.basename(game_data_dir)
        inner = os.path.join(game_data_dir, gamename)
        if os.path.isdir(inner):
            return inner

        subdirs = _list_subdirs(game_data_dir)
        if not subdirs and not os.path.isdir(game_data_dir):
            return game_data_dir

        if not subdirs:
            return game_data_dir      # flat layout
        if len(subdirs) == 1:
            return os.path.join(game_data_dir, subdirs[0])

        # Multiple variants without an explicit choice: prefer Windows.
        for kw in ["windows", "dos", "linux", "macintosh", "mac"]:
            for d in subdirs:
                if kw in d.lower():
                    return os.path.join(game_data_dir, d)
        return os.path.join(game_data_dir, subdirs[0])

    @staticmethod
    def _parse_scummvm_txt(path: str, gamename: str) -> str | None:
        """
        Return the ``engine:gameid`` token for *gamename*, or None.

        scummvm.txt format::
            <GameName>;<engine:gameid>;<version\\scummvm.exe>
        """
        from .base import _iter_text_lines

        if not os.path.isfile(path):
            return None
        for raw in _iter_text_lines(path):
            line = raw.strip().rstrip("\r")
            if not line:
                continue
            parts = line.split(";")
            if len(parts) >= 2 and parts[0].lower() == gamename.lower():
                return parts[1]
        return None
