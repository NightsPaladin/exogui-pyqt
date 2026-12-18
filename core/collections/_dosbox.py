"""Shared DOSBox argv builder for DOSBox-based collections (eXoDOS, eXoWin3x).

The build_launch_argv logic and its helpers were previously private methods of
eXoDOS.  eXoWin3x delegates to eXoDOS, but the helpers are called via ``self.``
and ``Collection.__getattr__`` proxies missing attributes to ``self.config``
(ProjectConfig), which never has them — so delegation across collections broke.
These are DOSBox-generic and both collections share them, so they live here as
a mixin both classes use.  All path lookups are relative to the *root* argument
(each collection's own root), never to a fixed collection.
"""

from __future__ import annotations

import os
import shutil
import sys
from typing import TYPE_CHECKING

from core.game_library import Game, LaunchVariant
from core.mt32 import mt32_override_conf

from ._shared import _map_to_macos
from .base import _iter_text_lines


class DOSBoxMixin:
    """DOSBox argv construction shared by DOSBox-based collections.

    Mixes in :meth:`build_launch_argv` and its helpers.  ``self.config`` and
    ``self.build_launch_argv`` callers come from the concrete collection.
    """

    if TYPE_CHECKING:  # supplied by the concrete Collection class that mixes this in
        from core.project import ProjectConfig

        config: ProjectConfig

        def launch_cwd(self, root: str) -> str: ...

    def build_launch_argv(
        self,
        root: str,
        game,
        emulators: dict[str, str],
        variant: str = "",  # noqa: ARG002 — ABC signature parity
        launch_variant: LaunchVariant | None = None,
        **kwargs,  # noqa: ARG002 — ABC signature parity
    ) -> tuple[list[str] | None, str]:
        if not game.game_dir:
            return None, f"Cannot determine game folder for '{game.title}'."
        gamedir_path = os.path.join(self.config.abs_scripts(root), game.game_dir)
        if not os.path.isdir(gamedir_path):
            return None, (
                f"Game scripts folder not found:\n{gamedir_path}\n\n"
                "The game may not be installed, or the game_dir is incorrect."
            )

        # When the variant specifies a ScummVM engine (eXoDOS exception.bsh), route
        # to the ScummVM launcher instead of DOSBox.
        if launch_variant is not None and launch_variant.engine == "scummvm":
            return self._scummvm_argv_from_variant(root, game, emulators, launch_variant)

        # Conf file: use variant override when present, else auto-detect.
        conf_name = launch_variant.conf if launch_variant is not None else ""
        game_conf: str | None
        if conf_name:
            game_conf = os.path.join(gamedir_path, conf_name)
            if not os.path.isfile(game_conf):
                # Fall back to the standard conf if the specific one is missing.
                game_conf = self._find_dosbox_conf(gamedir_path)
        else:
            game_conf = self._find_dosbox_conf(gamedir_path)

        if not game_conf:
            return None, (
                f"No DOSBox conf found in:\n{gamedir_path}\n\n"
                "Expected dosbox_linux.conf or dosbox.conf."
            )

        dosbox_cmd = self._resolve_dosbox_cmd(root, game, emulators)
        if dosbox_cmd is None:
            linux_cmd = self._read_dosbox_override(
                os.path.join(root, "eXo", "util", "dosbox_linux.txt"),
                game.gamename,
            )
            return None, (
                f"Required emulator is unavailable on macOS: {linux_cmd}\n\n"
                "This game's only supported emulator has no macOS build."
            )
        argv = dosbox_cmd.split()
        argv += ["-conf", game_conf]

        # Global platform options conf — each collection ships its own under
        # eXo/emulators/dosbox/ or eXo/util/ (the eXoWin3x patch moves the
        # util/ copy there).  Probe both, relative to this collection's root.
        for rel in (
            "eXo/emulators/dosbox",
            "eXo/util",
        ):
            global_conf = os.path.join(root, *rel.split("/"), self._global_options_name())
            if os.path.isfile(global_conf):
                argv += ["-conf", global_conf]
                break

        # MT-32 music: per-game confs target the old DOSBox-X schema, so on a
        # modern DOSBox-staging the built-in MT-32 never engages (relative
        # romdir + auto mididevice).  Append a generated override conf that
        # forces the MT-32 device with an absolute romdir.  No-op (returns "")
        # for non-staging emulators or when no ROM set is installed.
        mt32_conf = mt32_override_conf(
            root, dosbox_cmd, game_conf, self.launch_cwd(root)
        )
        if mt32_conf:
            argv += ["-conf", mt32_conf]

        argv += ["-nomenu", "-noconsole"]
        return argv, ""

    @staticmethod
    def _global_options_name() -> str:
        return (
            "options_macos.conf"
            if sys.platform == "darwin"
            else "options_linux.conf"
        )

    def _scummvm_argv_from_variant(
        self, root: str, game, emulators: dict[str, str], launch_variant
    ) -> tuple[list[str] | None, str]:
        """
        Build ScummVM argv using a LaunchVariant parsed from exception.bsh.

        Used when a DOSBox-collection game (eXoDOS) has a ScummVM play option
        listed in its exception.bsh.  The variant's scummvm_path is relative
        to the collection's eXo/ directory.
        """
        scummvm_id   = getattr(launch_variant, "scummvm_id", "")
        scummvm_path = getattr(launch_variant, "scummvm_path", "")
        extra_args   = list(getattr(launch_variant, "extra_args", []))

        if not scummvm_id:
            return None, f"No ScummVM game id in launch variant for '{game.title}'."

        # Path from bsh is relative to the eXo/ subdirectory.
        joined = os.path.join(root, "eXo", *scummvm_path.replace("\\", "/").split("/"))
        abs_path = joined if scummvm_path else ""

        cmd = emulators.get("scummvm") or shutil.which("scummvm") or "scummvm"
        argv = [cmd]
        scummvm_ini = self._find_scummvm_ini(root)
        if scummvm_ini:
            argv.append(f"--config={scummvm_ini}")
        argv += extra_args
        if abs_path:
            argv += ["-p", abs_path]
        argv.append(scummvm_id)
        return argv, ""

    @staticmethod
    def _find_scummvm_ini(root: str) -> str | None:
        """
        Find the collection's scummvm.ini.

        Tries ``eXo/util/scummvm.ini`` first (forward-compat), then
        ``eXo/emulators/scummvm/scummvm.ini`` where the current eXoDOS
        layout ships it.
        """
        for rel in ("eXo/util/scummvm.ini", "eXo/emulators/scummvm/scummvm.ini"):
            path = os.path.join(root, *rel.split("/"))
            if os.path.isfile(path):
                return path
        return None

    @staticmethod
    def _find_dosbox_conf(gamedir_path: str) -> str | None:
        """Return the best DOSBox config file found in *gamedir_path*."""
        for name in ("dosbox2_linux.conf", "dosbox_linux.conf", "dosbox.conf"):
            p = os.path.join(gamedir_path, name)
            if os.path.isfile(p):
                return p
        return None

    def _resolve_dosbox_cmd(self, root: str, game, emulators: dict[str, str]) -> str | None:
        """
        Resolve the DOSBox binary: per-game override → emulators dict → default.

        Resolution order on macOS:
          1. dosbox_macos.txt  — explicit per-game macOS override (bare command)
          2. dosbox_linux.txt  — Linux flatpak command translated via emulator_macos_map.txt
          3. config.default_emulator

        On Linux only dosbox_linux.txt is consulted (step 2), used directly.

        Returns None when the mapped macOS emulator is explicitly
        "unavailable" in emulator_macos_map.txt (e.g. 86Box).
        """
        gamename = getattr(game, "gamename", "") or ""

        if gamename:
            if sys.platform == "darwin":
                macos_file = os.path.join(root, "eXo", "util", "dosbox_macos.txt")
                override = self._read_dosbox_override(macos_file, gamename)
                if override:
                    if override in emulators and emulators[override]:
                        return emulators[override]
                    first_token = override.split()[0]
                    if os.path.isabs(first_token) and os.path.isfile(first_token):
                        return override
                    if shutil.which(first_token):
                        return override

                # No macOS override: translate the Linux command via the map.
                linux_file = os.path.join(root, "eXo", "util", "dosbox_linux.txt")
                linux_cmd = self._read_dosbox_override(linux_file, gamename)
                if linux_cmd:
                    macos_name = _map_to_macos(linux_cmd)
                    if macos_name:
                        return emulators.get(macos_name) or macos_name
                    if macos_name is None:
                        # Mapped to "unavailable" (e.g. 86Box) — fail with a
                        # clear message instead of launching the default binary.
                        return None
            else:
                linux_file = os.path.join(root, "eXo", "util", "dosbox_linux.txt")
                override = self._read_dosbox_override(linux_file, gamename)
                if override:
                    if override in emulators and emulators[override]:
                        return emulators[override]
                    first_token = override.split()[0]
                    if os.path.isabs(first_token) and os.path.isfile(first_token):
                        return override
                    if shutil.which(first_token):
                        return override

        default = self.config.default_emulator
        return emulators.get(default) or default

    @staticmethod
    def _read_dosbox_override(path: str, gamename: str) -> str | None:
        """
        Return the override command for *gamename* from a dosbox override file.

        File format::
            # comment
            <GameName>:<command>
            <GameName>:<family>:<command>   (three-field variant; last field is used)
        """
        if not os.path.isfile(path):
            return None
        for raw in _iter_text_lines(path):
            line = raw.strip().rstrip("\r")
            if not line or line.startswith("#"):
                continue
            parts = line.split(":", 2)
            if parts[0].lower() == gamename.lower():
                return parts[-1]  # last field is always the command
        return None
