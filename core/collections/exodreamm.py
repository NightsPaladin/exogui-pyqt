"""eXoDREAMM collection — LucasArts games via the DREAMM emulator.

Lite-mode Content/ inventory (derived from eXoDREAMM.torrent, 69 files):

  LITE  Content/!DREAMMmetadata.zip  12,793,928,796  (launch scripts + per-game data)
  NOT   Content/LaunchBox.zip             780,367,074  (Windows frontend)
  LITE  Content/XODREAMMMetadata.zip   2,103,982,838  (images + XML)
  NOT   eXo/eXoDREAMM/*                  ~6.5 GB          (per-game ZIPs)
  LITE  eXo/util/utilDRM.zip              260,833,993  (emulators + util)
  LITE  eXo/util/unzip.exe                    242,688  (excluded: .exe)
  LITE  eXoDREAMM ReadMe.txt                   14,416  (root readme)

No per-game data dir or Windows runtimes in Content/ — the generic rule
applies verbatim.

Mac launch (FIX-8, rewritten from the real launch scripts):

  eXo/eXoDREAMM/!DREAMM/<Game (Year)>/<Game (Year)>.bat
      → eXo/util/launch_drm.bat
      → DREAMM -option <aspect> -option <screen> -run <variant subdir>

where the user interactively picks a variant subdirectory (Floppy / CD /
"Other Languages" → language → sub-variant) of the game data dir.  On macOS
the native dreamm.app binary is always used — the dreamm.txt entries
(<version>\\dreamm.exe) are Windows-only version pins and are never
resolved; there is no wine and no .exe anywhere in the Mac launch path.
"""

from __future__ import annotations

import os
import shutil
from functools import lru_cache

from core.debug import dbg
from core.emulator_deps import get_spec
from core.project import _EXODREAMM_CONFIG
from core.torrent import default_is_lite

from .base import Collection, _list_subdirs

# launch_drm.bat defaults: aspect/screen come from FULL.SEL / WIN.SEL /
# AYES.SEL / ANO.SEL marker files set interactively at first launch.  The
# first choice offered (and the natural default) is fullscreen + fixed
# aspect — the same pair DREAMM's native macOS app launches with.
_ASPECT_DEFAULT = "window/fixaspect=true"
_SCREEN_DEFAULT = "window/fullscreen=true"


@lru_cache(maxsize=1)
def _dreamm_app_binary() -> str:
    """Return the executable inside dreamm.app, or '' when not installed.

    Mirrors the EmulatorSpec.check_app_paths lookup (GAP 18 / FIX-6 pattern).
    DREAMM is a native cross-platform port — on macOS it is dreamm.app, never
    a Windows .exe under wine.
    """
    spec = get_spec("dreamm")
    if spec is None:
        return ""
    for raw in spec.check_app_paths:
        app = os.path.expanduser(raw)
        if not os.path.isdir(app):
            continue
        bin_path = os.path.join(app, "Contents", "MacOS", "dreamm")
        if os.path.isfile(bin_path) and os.access(bin_path, os.X_OK):
            return bin_path
    return ""


class eXoDREAMM(Collection):  # noqa: N801
    config = _EXODREAMM_CONFIG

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

        # ── variant subdirectory (launch_drm.bat interactive picker) ─────────
        # launch_drm.bat lists the game data dir's subdirectories and lets the
        # user pick one (e.g. "Floppy", "Win", "Other Languages").  Exactly
        # one subdir → auto-pick; multiple → the GUI picker (variant=, see
        # dreamm_variants + the window.py pre-launch dialog); absent → the
        # data dir itself (flat layout, e.g. a single-extraction install).
        variant_dir = game_data_dir
        if variant:
            candidate = os.path.join(game_data_dir, variant)
            if os.path.isdir(candidate):
                variant_dir = candidate
            else:
                return None, (
                    f"Selected variant not found:\n{candidate}\n\n"
                    "Launch the game again to re-pick the variant."
                )
        else:
            subdirs = _list_subdirs(game_data_dir)
            if len(subdirs) > 1:
                return None, (
                    f"Multiple game variants found:\n{game_data_dir}\n\n"
                    f"{', '.join(subdirs)}\n\n"
                    "Pick a variant to launch."
                )
            if len(subdirs) == 1:
                variant_dir = os.path.join(game_data_dir, subdirs[0])

        # ── dreamm.txt: collection membership check only ─────────────────────
        # Format: `<Game (Year)>:<version>\dreamm.exe`.  On Windows the version
        # dir selects Emulators\DREAMM\<version>\dreamm.exe.  On macOS that pin
        # is irrelevant — launch_drm.bat's -run path never includes the
        # version and the native dreamm.app binary is always used — so the
        # entry only confirms the title is in the collection.
        if not self._dreamm_txt_has_entry(root, gamename):
            return None, (
                f"'{gamename}' not found in dreamm.txt.\n\n"
                "The Lite files may not be installed; try re-downloading the Lite set."
            )

        # ── binary resolution: settings override → dreamm.app → PATH ─────────
        # HARD RULE: the native dreamm binary only — never wine, never a
        # .exe, even though dreamm.txt entries reference dreamm.exe.
        cmd = emulators.get("dreamm") or _dreamm_app_binary() or shutil.which("dreamm")
        if not cmd:
            spec = get_spec("dreamm")
            url = spec.download_url if spec else "https://dreamm.aarongiles.com/"
            return None, (
                "DREAMM not found.\n\n"
                f"Install dreamm.app (e.g. from {url})\n"
                "or place a dreamm binary on the PATH."
            )

        # Argv shape ported verbatim from launch_drm.bat :game_launch
        # (aspect + screen defaults documented above).
        argv = [
            cmd,
            "-option", _ASPECT_DEFAULT,
            "-option", _SCREEN_DEFAULT,
            "-run", variant_dir,
        ]
        dbg(f"[exodreamm] {gamename}: {' '.join(argv)}")
        return argv, ""

    def dreamm_variants(self, root: str, game) -> list[str]:
        """
        Return the launchable variant subdirectory names for a DREAMM game.

        Mirrors scummvm_variants(): ``[]`` for non-eXoDREAMM calls, missing
        data, or single/zero-subdir layouts; otherwise the subdir names in
        deterministic priority (CD > Floppy > first-alphabetical remainder).
        The GUI shows a picker when more than one entry is returned.
        """
        if self.config.id != "exodreamm":
            return []
        gamename = game.game_dir
        if not gamename:
            return []
        game_data_dir = os.path.join(self.config.abs_game_data(root), gamename)
        if not os.path.isdir(game_data_dir):
            return []
        subdirs = _list_subdirs(game_data_dir)
        if len(subdirs) <= 1:
            return []
        cd = [d for d in subdirs if d.lower() in ("cd", "cdrom", "cddrive")]
        floppy = [d for d in subdirs if "floppy" in d.lower()]
        rest = [d for d in subdirs if d not in cd and d not in floppy]
        return cd + floppy + rest

    @staticmethod
    def _dreamm_txt_has_entry(root: str, gamename: str) -> bool:
        """Return True when *gamename* has a line in eXo/util/dreamm.txt.

        Format (62 lines): ``<Game (Year)>:<version>\\dreamm.exe``.  The
        version/exe part is Windows-only and ignored on macOS (see
        build_launch_argv).
        """
        from .base import _iter_text_lines

        path = os.path.join(root, "eXo", "util", "dreamm.txt")
        if not os.path.isfile(path):
            return False
        for raw in _iter_text_lines(path):
            line = raw.strip().rstrip("\r")
            if not line or ":" not in line:
                continue
            name = line.split(":", 1)[0]
            if name.lower() == gamename.lower():
                return True
        return False

    def is_lite_file(self, parts: list[str]) -> bool:
        return default_is_lite(parts)
