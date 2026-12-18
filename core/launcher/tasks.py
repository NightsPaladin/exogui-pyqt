"""QRunnable task classes for launching, installing, and uninstalling games."""

import errno
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from typing import Optional

from PyQt6.QtCore import QRunnable, pyqtSlot

from core.debug import dbg
from core.launcher.signals import (
    FetchSignals,
    InstallSignals,
    LaunchSignals,
    LiteDownloadSignals,
)
from core.utils import augment_path_env


def _is_safe_zip_path(member: str, dest_dir: str) -> bool:
    """Return True if extracting *member* to *dest_dir* stays within *dest_dir*."""
    dest_dir = os.path.realpath(dest_dir)
    target = os.path.realpath(os.path.join(dest_dir, member))
    return target.startswith(dest_dir + os.sep) or target == dest_dir


class NativeLaunchTask(QRunnable):
    """
    Launch a game via a directly-built argv.

    Bypasses all shell scripts — the argv is constructed by the collection's
    build_launch_argv from the collection configuration and game metadata.
    """

    def __init__(self, game_id: str, argv: list[str], cwd: str,
                 signals: "LaunchSignals",
                 emulators: dict[str, str] | None = None):
        super().__init__()
        self.game_id   = game_id
        self.argv      = argv
        self.cwd       = cwd
        self.signals   = signals
        self._emulators = emulators or {}
        self.setAutoDelete(True)

    @pyqtSlot()
    def run(self):
        self.signals.started.emit(self.game_id)
        try:
            env = os.environ.copy()
            env = augment_path_env(env)
            if sys.platform.startswith("linux"):
                if "XDG_RUNTIME_DIR" not in env:
                    try:
                        xdg_dir = f"/run/user/{os.getuid()}"
                        if os.path.isdir(xdg_dir):
                            env["XDG_RUNTIME_DIR"] = xdg_dir
                    except AttributeError:
                        pass

            from core.mac_shortcuts import disable_conflicting_shortcuts, restore_shortcuts
            _saved = disable_conflicting_shortcuts()
            try:
                result = subprocess.run(self.argv, env=env, cwd=self.cwd, timeout=3600)
            except subprocess.TimeoutExpired:
                self.signals.error.emit(self.game_id, "Launch timed out after 1 hour")
                return
            finally:
                restore_shortcuts(_saved)
            self.signals.finished.emit(self.game_id, result.returncode)
        except Exception as exc:
            self.signals.error.emit(self.game_id, str(exc))


class LaunchTask(QRunnable):
    def __init__(self, game_id: str, helper: str, gamedir: str, gamename: str,
                 signals: "LaunchSignals",
                 emulators: dict[str, str] | None = None):
        super().__init__()
        self.game_id = game_id
        self.helper = helper
        self.gamedir = gamedir
        self.gamename = gamename
        self.signals = signals
        self._emulators = emulators or {}
        self.setAutoDelete(True)

    @staticmethod
    def _emu_env_key(name: str) -> str:
        """Normalise a family name to a EXOGUI_EMU_* env-var key.

        E.g. "dosbox-staging" → "EXOGUI_EMU_DOSBOX_STAGING"
        """
        return "EXOGUI_EMU_" + re.sub(r"[^A-Z0-9]", "_", name.upper())

    @staticmethod
    def _cmd_available(cmd: str) -> bool:
        """Return True if the first token of *cmd* resolves to an executable."""
        if not cmd:
            return False
        first = cmd.split()[0]
        if os.path.isabs(first):
            return os.path.isfile(first) and os.access(first, os.X_OK)
        return shutil.which(first) is not None

    @pyqtSlot()
    def run(self):
        self.signals.started.emit(self.game_id)
        try:
            env = os.environ.copy()
            env = augment_path_env(env)

            if sys.platform.startswith("linux"):
                # Ensure PipeWire/PulseAudio session sockets are reachable from
                # the subprocess.  When the GUI is launched via a desktop file or
                # custom launcher, XDG_RUNTIME_DIR may be absent from the inherited
                # environment, which prevents flatpak audio from working.
                if "XDG_RUNTIME_DIR" not in env:
                    try:
                        xdg_dir = f"/run/user/{os.getuid()}"
                        if os.path.isdir(xdg_dir):
                            env["XDG_RUNTIME_DIR"] = xdg_dir
                    except AttributeError:
                        pass

            # Set emulator override env vars so the shell scripts can respect them.
            # Each entry: EXOGUI_EMU_<FAMILY>=<command>
            # Global fallback: EXOGUI_EMU_FALLBACK_CMD = first available command.
            fallback_cmd = ""
            for name, cmd in self._emulators.items():
                if not name or not cmd:
                    continue
                env[self._emu_env_key(name)] = cmd
                if not fallback_cmd and self._cmd_available(cmd):
                    fallback_cmd = cmd
            if fallback_cmd:
                env["EXOGUI_EMU_FALLBACK_CMD"] = fallback_cmd

            # Suppress macOS Ctrl+Arrow shortcuts (Spaces / Mission Control)
            # while the game runs so they don't steal input from DOSBox.
            # All DOSBox F-key controls (Ctrl+F1, Ctrl+F10 …) are unaffected.
            from core.mac_shortcuts import disable_conflicting_shortcuts, restore_shortcuts
            _saved_shortcuts = disable_conflicting_shortcuts()
            try:
                result = subprocess.run(
                    ["/usr/bin/env", "bash", self.helper, self.gamedir, self.gamename],
                    env=env,
                    timeout=3600,
                    # No explicit cwd — the helper itself cd's to the right place
                )
            except subprocess.TimeoutExpired:
                self.signals.error.emit(self.game_id, "Launch timed out after 1 hour")
                return
            finally:
                restore_shortcuts(_saved_shortcuts)

            self.signals.finished.emit(self.game_id, result.returncode)
        except Exception as exc:
            self.signals.error.emit(self.game_id, str(exc))


class InstallTask(QRunnable):
    def __init__(self, game_id: str, zip_path: str, dest_dir: str,
                 signals: "InstallSignals", extra_zip_path: str = "",
                 extra_extract_dir: str = ""):
        super().__init__()
        self.game_id = game_id
        self.zip_path = zip_path
        self.dest_dir = dest_dir
        self.signals = signals
        self.extra_zip_path = extra_zip_path
        self.extra_extract_dir = extra_extract_dir
        self.setAutoDelete(True)

    @pyqtSlot()
    def run(self):
        try:
            with zipfile.ZipFile(self.zip_path, "r") as zf:
                members = zf.namelist()
                total = len(members)
                for i, member in enumerate(members):
                    if not _is_safe_zip_path(member, self.dest_dir):
                        dbg(f"InstallTask: skipping unsafe path: {member}")
                        continue
                    zf.extract(member, self.dest_dir)
                    self.signals.progress.emit(self.game_id, i + 1, total)
        except Exception as exc:
            zip_name = os.path.basename(self.zip_path)
            self.signals.finished.emit(
                self.game_id, False,
                f"Failed to extract '{zip_name}':\n{exc}"
            )
            return

        if self.extra_zip_path and os.path.isfile(self.extra_zip_path):
            extra_dest = self.extra_extract_dir or self.dest_dir
            try:
                with zipfile.ZipFile(self.extra_zip_path, "r") as zf:
                    for member in zf.namelist():
                        if not _is_safe_zip_path(member, extra_dest):
                            dbg(f"InstallTask: skipping unsafe extra path: {member}")
                            continue
                        zf.extract(member, extra_dest)
            except Exception:
                pass  # GameData extras are optional

        self.signals.finished.emit(self.game_id, True, "")


class UninstallTask(QRunnable):
    def __init__(self, game_id: str, game_dir: str, signals: "InstallSignals"):
        super().__init__()
        self.game_id  = game_id
        self.game_dir = game_dir
        self.signals  = signals
        self.setAutoDelete(True)

    @pyqtSlot()
    def run(self):
        try:
            # On macOS, HFS+/APFS directories can contain synthetic ._* (AppleDouble)
            # resource-fork entries that appear in os.listdir() but cannot be unlinked
            # directly — they vanish automatically when their real sibling is removed.
            # Collect non-ENOENT errors; skip ENOENT so the walk continues.
            first_error: list[Exception] = []

            def _onerror(_func, _path, exc_info):
                err = exc_info[1]
                if isinstance(err, OSError) and err.errno == errno.ENOENT:
                    return  # synthetic ._* entry — ignore
                if not first_error:
                    first_error.append(err)

            shutil.rmtree(self.game_dir, onerror=_onerror)

            if os.path.isdir(self.game_dir):
                raise first_error[0] if first_error else OSError(
                    f"Directory still exists after removal: {self.game_dir}"
                )

            self.signals.finished.emit(self.game_id, True, "")
        except Exception as exc:
            self.signals.finished.emit(
                self.game_id, False,
                f"Failed to remove '{os.path.basename(self.game_dir)}':\n{exc}"
            )
