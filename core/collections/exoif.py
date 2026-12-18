"""eXoIF collection — Interactive Fiction.

Lite-mode Content/ inventory (derived from eXoIF.torrent, 2342 files):

  LITE  Content/!IFmetadata.zip        4,333,428,412  (launch scripts + per-game data)
  LITE  Content/IFBooks.zip            3,019,755,779  (books — media add-on)
  LITE  Content/IFMagazines.zip        8,454,342,544  (magazines — media add-on)
  LITE  Content/IFSoundtracks.zip      4,369,922,763  (soundtracks — media add-on)
  NOT   Content/LaunchBox.zip              639,633,653  (Windows frontend)
  LITE  Content/XOIFMetadata.zip       5,514,187,561  (images + XML)
  NOT   eXo/eXoIF/*                     ~10 GB          (per-game ZIPs)
  LITE  eXo/util/utilIF.zip            1,739,056,414  (emulators + util)
  LITE  eXo/util/unzip.exe                    242,688  (excluded: .exe)
  LITE  eXoIF ReadMe.txt                        77,779  (root readme)

No per-game data dir or Windows runtimes in Content/ — the generic rule
applies verbatim.
"""

from __future__ import annotations

import os
import re
import shutil
import sys

from core.project import _EXOIF_CONFIG
from core.torrent import default_is_lite

from .base import Collection, _list_subdirs

# ── interpreter dispatch (GAP 13) ────────────────────────────────────────────
# Platform subdirectory name (case-insensitive) → macOS interpreter.  The
# mapping mirrors eXo/util/launch_if.bat: the Windows .bat routes each
# platform folder to a bundled interpreter; we keep only the interpreters
# with a macOS build.  Iteration order defines the preference when a game
# ships multiple Mac-runnable platform directories.
_INTERPRETER_PRIORITY: dict[str, str] = {
    "glulxe":      "glulxe",
    "winfrotz":    "frotz",
    "gargoyle":    "gargoyle",
    "tads":        "qtads",
    "msdos":       "dosbox-staging",
    "windows9x":   "dosbox-staging",
    "windows":     "dosbox-staging",
    "batch":       "dosbox-staging",
}

# Story-file extension fallbacks per interpreter, used when the platform
# directory has no launch.file.  Order within a list = preference.
_STORY_EXTS: dict[str, tuple[str, ...]] = {
    "frotz":      (".z5", ".z3", ".z8", ".dat"),
    "glulxe":     (".ulb", ".blb"),
    "gargoyle":   (".g", ".data", ".scummvimg"),
    "qtads":      (".g",),
}

# XML <Series> "Platform: X" spelling → macOS interpreter.  The catalogue
# (xml/all/Interactive Fiction.xml) uses human-readable platform names, not
# the launch-script subdirectory names that _INTERPRETER_PRIORITY keys on.
# Only platforms that have a macOS build are listed; any platform absent from
# this table has no Mac-runnable interpreter.  Kept separate from
# _INTERPRETER_PRIORITY because the two name spaces diverge (e.g. "MS-DOS"
# here vs "msdos" there) and only the launch path needs the subdir form.
_XML_PLATFORM2INT: dict[str, str] = {
    "glulxe":          "glulxe",
    "winfrotz":        "frotz",
    "gargoyle":        "gargoyle",
    "tads":            "qtads",
    "ms-dos":          "dosbox-staging",
    "msdos":           "dosbox-staging",
    "windows":         "dosbox-staging",
    "windows 9x":      "dosbox-staging",
    "windows 3.11":    "dosbox-staging",
    "batch":           "dosbox-staging",
}


class eXoIF(Collection):  # noqa: N801
    config = _EXOIF_CONFIG

    @property
    def can_native_launch(self) -> bool:
        return True

    # ── per-game availability (GAP 13) ────────────────────────────────────────
    # A game is Mac-runnable when at least one of its platform variants maps to
    # an interpreter in _INTERPRETER_PRIORITY *and* that interpreter is
    # installed.  GameLibrary.resolve_platform_availability() calls these.

    def _interpreter_for(self, platform: str) -> str:
        from core import emulator_deps
        name = _XML_PLATFORM2INT.get(platform.strip().lower())
        if name and emulator_deps.is_emulator_available(name):
            return name
        return ""

    def platforms_runnable(self, game) -> list[str]:
        series = getattr(game, "series", "") or ""
        if "platform:" not in series.lower():
            return []
        return list(re.findall(r"platform:\s*([^;]+)", series, flags=re.I))

    def build_launch_argv(
        self,
        root: str,
        game,
        emulators: dict[str, str],
        variant: str = "",
        launch_variant=None,  # noqa: ARG002 — ABC signature parity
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

        # ── pick the platform directory (GAP 13) ─────────────────────────
        # The platform subdirectory name IS the interpreter selector
        # (launch_if.bat maps each name to a bundled emulator).  When
        # several Mac-runnable variants exist, pick by _INTERPRETER_PRIORITY.
        subdirs = _list_subdirs(game_data_dir)
        if not subdirs:
            return None, (
                f"No platform directory found:\n{game_data_dir}\n\n"
                "Install the game first via Download & Install."
            )

        if variant:
            selected = next((d for d in subdirs if d.lower() == variant.lower()), None)
            if selected is None:
                return None, f"Platform '{variant}' not found for '{game.title}'."
        else:
            selected = self._pick_platform_dir(subdirs)
            if selected is None:
                # No Mac-runnable platform directory (HUGO, Quest, SUDS,
                # DREAMM, MAME, VICE, AppleWin, Stella, openMSX, qemu, …).
                return None, (
                    f"Required emulator is unavailable on macOS: {subdirs[0]}\n\n"
                    "This game's only supported emulator has no macOS build."
                )

        platform_dir = os.path.join(game_data_dir, selected)
        interpreter = _INTERPRETER_PRIORITY[selected.lower()]

        if interpreter == "dosbox-staging":
            return self._dosbox_argv(root, platform_dir, emulators)

        # ── resolve the story file ───────────────────────────────────────
        # launch.file names the story file explicitly (mirrors launch_if.bat);
        # otherwise fall back to the interpreter's known story-file extensions.
        story = self._find_story_file(platform_dir, interpreter)
        if not story:
            return None, (
                f"No story file found in:\n{platform_dir}\n\n"
                "The game data may be incomplete."
            )

        cmd = emulators.get(interpreter) or shutil.which(interpreter) or interpreter
        argv = [cmd, story]

        # param.exo carries extra interpreter parameters, one per line
        # (launch_if.bat: `set /p param=<param.exo`).
        param_exo = os.path.join(platform_dir, "param.exo")
        if os.path.isfile(param_exo):
            try:
                with open(param_exo, errors="replace") as fh:
                    for line in fh:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            argv.append(line)
            except OSError:
                pass

        return argv, ""

    @staticmethod
    def _pick_platform_dir(subdirs: list[str]) -> str | None:
        """Return the best Mac-runnable platform dir, or None.

        Preference follows _INTERPRETER_PRIORITY (dict order); ties between
        directories mapping to the same interpreter keep the first in
        sorted (alphabetical) order.
        """
        best_dir = None
        best_rank = None
        for d in subdirs:  # _list_subdirs already returns sorted names
            inter = _INTERPRETER_PRIORITY.get(d.lower())
            if inter is None:
                continue
            rank = list(_INTERPRETER_PRIORITY).index(d.lower())
            if best_rank is None or rank < best_rank:
                best_dir = d
                best_rank = rank
        return best_dir

    def _dosbox_argv(
        self, root: str, platform_dir: str, emulators: dict[str, str]
    ) -> tuple[list[str] | None, str]:
        """Build the DOSBox argv for MSDOS/Windows9x platform directories.

        The game's own conf (dosbox.conf / dosbox-x.conf) pins the mounted
        game; the collection-level options conf adds global DOSBox options
        (same shape as the eXoDOS global conf lookup in _dosbox.py).
        """
        game_conf = None
        for name in ("dosbox.conf", "dosbox-x.conf"):
            p = os.path.join(platform_dir, name)
            if os.path.isfile(p):
                game_conf = p
                break
        if not game_conf:
            return None, (
                f"No DOSBox conf found in:\n{platform_dir}\n\n"
                "Expected dosbox.conf or dosbox-x.conf."
            )

        cmd = (
            emulators.get("dosbox-staging")
            or shutil.which("dosbox-staging")
            or "dosbox-staging"
        )
        argv = [cmd]
        argv += ["-conf", game_conf]

        # Global platform options conf — probe both standard locations
        # relative to the collection root.
        for rel in ("eXo/emulators/dosbox", "eXo/util"):
            global_conf = os.path.join(root, *rel.split("/"), self._global_options_name())
            if os.path.isfile(global_conf):
                argv += ["-conf", global_conf]
                break

        argv += ["-nomenu", "-noconsole"]
        return argv, ""

    @staticmethod
    def _global_options_name() -> str:
        return (
            "options_macos.conf"
            if sys.platform == "darwin"
            else "options_linux.conf"
        )

    @staticmethod
    def _find_story_file(platform_dir: str, interpreter: str) -> str | None:
        """Return the story file path for *platform_dir*, or None.

        Reads launch.file first (the story filename, relative to the platform
        directory — mirrors launch_if.bat).  When absent, falls back to the
        interpreter's known story-file extensions in preference order.
        """
        launch_file = os.path.join(platform_dir, "launch.file")
        if os.path.isfile(launch_file):
            try:
                with open(launch_file, errors="replace") as fh:
                    name = fh.readline().strip()
            except OSError:
                name = ""
            if name:
                candidate = os.path.join(platform_dir, name)
                if os.path.isfile(candidate):
                    return candidate
            # launch.file present but names a missing file: fail rather
            # than guess (the .bat would error the same way).
            return None

        try:
            files = sorted(os.listdir(platform_dir))
        except OSError:
            return None

        for ext in _STORY_EXTS.get(interpreter, ()):
            for f in files:
                if f.startswith(("_", "!")):
                    continue
                if f.lower().endswith(ext) and os.path.isfile(os.path.join(platform_dir, f)):
                    return os.path.join(platform_dir, f)
        return None

    def is_lite_file(self, parts: list[str]) -> bool:
        return default_is_lite(parts)
