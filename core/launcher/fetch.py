"""Fetch, setup, and Lite download task classes."""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from typing import Optional

from PyQt6.QtCore import QRunnable, pyqtSlot

from core import aria_index as _aria_index
from core.collections.base import Collection
from core.debug import dbg
from core.launcher.signals import (
    FetchSignals,
    InstallSignals,
    LaunchSignals,
    LiteDownloadSignals,
)
from core.launcher.tasks import _is_safe_zip_path
from core.torrent import parse as _parse_torrent
from core.utils import augment_path_env

# ── aria2c progress parsing ───────────────────────────────────────────────────

_ARIA_PCT_RE = re.compile(r"\((\d{1,3})%\)")


def _parse_aria_progress(line: str) -> int | None:
    """Extract completion percentage from an aria2c status line, or None."""
    m = _ARIA_PCT_RE.search(line)
    return int(m.group(1)) if m else None


def _stream_with_timeout(stream, timeout: float = 300.0,
                         cancel_event: threading.Event | None = None):
    """Iterate *stream* lines, stopping after *timeout* seconds or cancellation."""
    deadline = threading.Event()
    def _set_deadline():
        if not deadline.is_set():
            deadline.set()
    timer = threading.Timer(timeout, _set_deadline)
    timer.daemon = True
    timer.start()
    try:
        for line in stream:
            if cancel_event and cancel_event.is_set():
                break
            if deadline.is_set():
                break
            yield line.rstrip()
    finally:
        timer.cancel()


# ── fetch task (acquire ZIP via local copy or torrent, then extract) ──────────

class FetchTask(QRunnable):
    """
    Download (or copy) a game ZIP then extract it.

    Acquisition priority:
      1. Local/network source path — look for ``<gamename>.zip`` there and copy
         it to the project ZIP directory.
      2. Torrent fallback — use aria2c to download the specific file from the
         full project torrent (requires ``index.txt`` and the ``.torrent`` file).

    Emits FetchSignals throughout both phases.
    """

    def __init__(
        self,
        game_id:          str,
        gamename:         str,          # e.g. "Dune 2 - The Building of a Dynasty (1992)"
        zip_dest_dir:     str,          # where to place the downloaded ZIP
        extract_dir:      str,          # where to extract (usually same as zip_dest_dir)
        aria_index_path:  str,
        torrent_path:     str,
        zip_source_path:  str,          # user-configured local/network path (may be "")
        signals:              "FetchSignals",
        gamedata_zip_dir:     str = "",  # Content/GameData/<project>/ on disk (may be "")
        gamedata_extract_dir: str = "",  # collection root for GameData extraction (may be "")
        gamedata_source_path: str = "",  # local/network GameData ZIP directory (may be ""),
    ):
        super().__init__()
        self.game_id          = game_id
        self.gamename         = gamename
        self.zip_dest_dir     = zip_dest_dir
        self.extract_dir      = extract_dir
        self.aria_index_path  = aria_index_path
        self.torrent_path     = torrent_path
        self.zip_source_path  = zip_source_path
        self.signals          = signals
        self.gamedata_zip_dir     = gamedata_zip_dir
        self.gamedata_extract_dir = gamedata_extract_dir
        self.gamedata_source_path = gamedata_source_path
        self._cancel              = threading.Event()
        self._proc: subprocess.Popen | None = None
        self.setAutoDelete(True)

    def cancel(self) -> None:
        """Signal this task to stop at the next cancellation checkpoint."""
        self._cancel.set()
        proc = self._proc
        if proc is not None:
            with contextlib.suppress(OSError):
                proc.terminate()

    @pyqtSlot()
    def run(self) -> None:
        zip_filename  = self.gamename + ".zip"
        final_zip     = os.path.join(self.zip_dest_dir, zip_filename)
        gamedata_zip  = (
            os.path.join(self.gamedata_zip_dir, zip_filename)
            if self.gamedata_zip_dir else ""
        )

        # Phase 1: acquire game ZIP ───────────────────────────────────────────
        try:
            acquired = self._acquire(zip_filename, final_zip)
        except Exception as exc:
            self.signals.finished.emit(self.game_id, False, str(exc))
            return

        if not acquired:
            if self._cancel.is_set():
                self.signals.cancelled.emit(self.game_id)
            else:
                self.signals.finished.emit(
                    self.game_id, False,
                    f"Could not acquire '{zip_filename}'.\n\n"
                    "The file was not found at the configured ZIP source path, "
                    "and the torrent download failed or was unavailable.\n\n"
                    "Please check your ZIP Source setting in preferences, or ensure "
                    "aria2c is installed and the torrent file is present."
                )
            return

        # Phase 2: extract game ZIP ───────────────────────────────────────────
        self.signals.phase_changed.emit(self.game_id, "Extracting…")
        try:
            with zipfile.ZipFile(final_zip, "r") as zf:
                members = zf.namelist()
                total = len(members)
                for i, member in enumerate(members):
                    if self._cancel.is_set():
                        self.signals.cancelled.emit(self.game_id)
                        return
                    if not _is_safe_zip_path(member, self.extract_dir):
                        dbg(f"FetchTask: skipping unsafe path: {member}")
                        continue
                    zf.extract(member, self.extract_dir)
                    self.signals.progress.emit(self.game_id, i + 1, total)
        except Exception as exc:
            self.signals.finished.emit(
                self.game_id, False,
                f"Failed to extract '{zip_filename}':\n{exc}"
            )
            return

        # Phase 3 & 4: GameData extras (best-effort, eXoDOS only) ────────────
        if gamedata_zip and not self._cancel.is_set():
            if not os.path.isfile(gamedata_zip):
                with contextlib.suppress(Exception):
                    self._acquire_media(zip_filename, gamedata_zip)
            if not self._cancel.is_set() and os.path.isfile(gamedata_zip):
                extras_dest = self.gamedata_extract_dir or self.extract_dir
                self.signals.phase_changed.emit(self.game_id, "Extracting extras…")
                try:
                    with zipfile.ZipFile(gamedata_zip, "r") as zf:
                        members = zf.namelist()
                        total = len(members)
                        for i, member in enumerate(members):
                            if self._cancel.is_set():
                                break
                            if not _is_safe_zip_path(member, extras_dest):
                                dbg(f"FetchTask: skipping unsafe extra path: {member}")
                                continue
                            zf.extract(member, extras_dest)
                            self.signals.progress.emit(self.game_id, i + 1, total)
                except Exception:
                    pass  # extras are optional

        self.signals.finished.emit(self.game_id, True, "")

    # ── acquisition helpers ───────────────────────────────────────────────────

    def _acquire(self, zip_filename: str, final_zip: str) -> bool:
        """
        Try to get the ZIP into *final_zip*.  Returns True on success.

        Tries local source first; falls back to torrent automatically.
        """
        os.makedirs(self.zip_dest_dir, exist_ok=True)

        # 1. Local/network source
        if self.zip_source_path:
            source_zip = os.path.join(self.zip_source_path, zip_filename)
            dbg(f"FetchTask: checking zip source: {source_zip}")
            if os.path.isfile(source_zip):
                dbg("FetchTask: found at zip source — copying")
                return self._copy_from_source(source_zip, final_zip)
            dbg("FetchTask: not at zip source — falling back to torrent")

        # 2. Torrent via aria2c
        return self._download_torrent(zip_filename, final_zip)

    def _copy_from_source(self, source_zip: str, final_zip: str) -> bool:
        """Copy *source_zip* to *final_zip* with byte-level progress."""
        self.signals.phase_changed.emit(
            self.game_id,
            f"Copying from {os.path.dirname(source_zip)}…",
        )
        try:
            total = os.path.getsize(source_zip)
            copied = 0
            chunk = 1 << 20  # 1 MiB chunks
            # Write to a temp file then rename atomically
            tmp = final_zip + ".tmp"
            with open(source_zip, "rb") as src, open(tmp, "wb") as dst:
                while True:
                    if self._cancel.is_set():
                        with contextlib.suppress(OSError):
                            os.unlink(tmp)
                        return False
                    buf = src.read(chunk)
                    if not buf:
                        break
                    dst.write(buf)
                    copied += len(buf)
                    if total > 0:
                        self.signals.progress.emit(self.game_id, copied, total)
            os.replace(tmp, final_zip)
            return True
        except OSError as exc:
            # Clean up temp if it exists
            with contextlib.suppress(OSError):
                os.unlink(final_zip + ".tmp")
            raise RuntimeError(f"Failed to copy ZIP from source:\n{exc}") from exc

    def _download_torrent(self, zip_filename: str, final_zip: str) -> bool:
        """Download *zip_filename* from the project torrent using aria2c."""
        if not self.torrent_path or not os.path.isfile(self.torrent_path):
            return False

        if self._cancel.is_set():
            return False

        aria2c_cmd = _aria_index.find_aria2c()
        if not aria2c_cmd:
            return False

        # Resolve file index: prefer index.txt (fast lookup); fall back to
        # parsing the torrent directly for Lite installs that have no index.txt.
        file_index: int | None = None
        dbg(f"FetchTask: looking up '{self.gamename}' in index: {self.aria_index_path}")
        index = _aria_index.load_index(self.aria_index_path)
        entry = index.get(self.gamename)
        if entry:
            file_index = entry.game_index
            dbg(f"FetchTask: found in index.txt at file_index={file_index}")
        else:
            dbg(f"FetchTask: not in index.txt — parsing torrent: {self.torrent_path}")
            try:
                torrent_info = _parse_torrent(self.torrent_path)
                indices = torrent_info.select_game(zip_filename)
                if indices:
                    file_index = indices[0]
                    dbg(f"FetchTask: found in torrent at file_index={file_index} (of {len(torrent_info.files)} files)")
                else:
                    dbg(f"FetchTask: '{zip_filename}' not found in torrent")
            except Exception as exc:
                dbg(f"FetchTask: torrent parse failed: {exc}")

        if file_index is None:
            dbg("FetchTask: cannot resolve file index — aborting torrent download")
            return False

        self.signals.phase_changed.emit(self.game_id, "Downloading via torrent…")
        self.signals.progress.emit(self.game_id, 0, 100)

        # aria2c must run from a temp working directory so it doesn't litter
        # the project root with partial files.
        with tempfile.TemporaryDirectory(prefix="exogui_dl_") as tmpdir:
            argv = _aria_index.build_aria2c_command(
                aria2c_cmd,
                self.torrent_path,
                [(file_index, zip_filename)],
            )

            env = os.environ.copy()
            env = augment_path_env(env)

            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=tmpdir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                )
                self._proc = proc
                for line in _stream_with_timeout(proc.stdout, cancel_event=self._cancel):  # type: ignore[union-attr]
                    if self._cancel.is_set():
                        proc.terminate()
                        break
                    pct = _parse_aria_progress(line)
                    if pct is not None:
                        self.signals.progress.emit(self.game_id, pct, 100)
                proc.wait()
            except (OSError, subprocess.SubprocessError):
                return False
            finally:
                self._proc = None

            if proc.returncode != 0:
                return False

            # Find the downloaded file (aria2c may create subdirs)
            downloaded = None
            for dirpath, _, files in os.walk(tmpdir):
                for fname in files:
                    if fname == zip_filename:
                        downloaded = os.path.join(dirpath, fname)
                        break

            if not downloaded or not os.path.isfile(downloaded):
                return False

            # Verify non-empty
            if os.path.getsize(downloaded) == 0:
                return False

            shutil.move(downloaded, final_zip)
            return True

    def _acquire_media(self, zip_filename: str, gamedata_zip: str) -> bool:
        """Copy or download the GameData extras ZIP. Best-effort."""
        if self._cancel.is_set():
            return False

        # 1. Local/network source
        if self.gamedata_source_path:
            source = os.path.join(self.gamedata_source_path, zip_filename)
            if os.path.isfile(source):
                self.signals.phase_changed.emit(self.game_id, "Copying extras…")
                try:
                    os.makedirs(os.path.dirname(gamedata_zip), exist_ok=True)
                    shutil.copy2(source, gamedata_zip)
                    return True
                except OSError:
                    pass  # fall through to torrent

        # 2. Torrent fallback
        if not self.torrent_path or not os.path.isfile(self.torrent_path):
            return False
        if self._cancel.is_set():
            return False

        aria2c_cmd = _aria_index.find_aria2c()
        if not aria2c_cmd:
            return False

        index = _aria_index.load_index(self.aria_index_path)
        entry = index.get(self.gamename)
        if not entry or not entry.media_index:
            return False

        self.signals.phase_changed.emit(self.game_id, "Downloading extras via torrent…")
        self.signals.progress.emit(self.game_id, 0, 100)

        os.makedirs(os.path.dirname(gamedata_zip), exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="exogui_dl_") as tmpdir:
            argv = _aria_index.build_aria2c_command(
                aria2c_cmd,
                self.torrent_path,
                [(entry.media_index, zip_filename)],
            )
            env = os.environ.copy()
            env = augment_path_env(env)

            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=tmpdir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                )
                self._proc = proc
                for line in _stream_with_timeout(proc.stdout, cancel_event=self._cancel):  # type: ignore[union-attr]
                    if self._cancel.is_set():
                        proc.terminate()
                        break
                    pct = _parse_aria_progress(line)
                    if pct is not None:
                        self.signals.progress.emit(self.game_id, pct, 100)
                proc.wait()
            except (OSError, subprocess.SubprocessError):
                return False
            finally:
                self._proc = None

            if proc.returncode != 0:
                return False

            downloaded = None
            for dirpath, _, fnames in os.walk(tmpdir):
                for fname in fnames:
                    if fname == zip_filename:
                        downloaded = os.path.join(dirpath, fname)
                        break

            if not downloaded or not os.path.isfile(downloaded):
                return False
            if os.path.getsize(downloaded) == 0:
                return False

            shutil.move(downloaded, gamedata_zip)
            return True


class SetupTask(QRunnable):
    """
    Extract already-downloaded Content/*.zip files into a collection root.

    This is the programmatic equivalent of the Windows setup .bat script that
    ships with every eXo collection.  It handles the case where the user has
    a full torrent download on disk but the metadata ZIPs haven't been
    extracted yet (Content/XO*Metadata.zip, Content/!*metadata.zip, etc.).

    Uses the same signals class as LiteDownloadTask for UI reuse.
    """

    def __init__(self, collection_root: str, signals: "LiteDownloadSignals"):
        super().__init__()
        self.collection_root = collection_root
        self.signals = signals
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @pyqtSlot()
    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:
            self.signals.finished.emit(False, str(exc))

    def _run(self) -> None:
        content_dir = os.path.join(self.collection_root, "Content")
        util_dir    = os.path.join(self.collection_root, "eXo", "util")
        os.makedirs(util_dir, exist_ok=True)
        skipped: list[str] = []

        try:
            zips = sorted(os.listdir(content_dir))
        except OSError:
            self.signals.finished.emit(False, f"Content directory not found: {content_dir}")
            return

        # Content/*.zip: extract to collection root
        for fname in zips:
            if self._cancel.is_set():
                self.signals.cancelled.emit()
                return
            if not fname.endswith(".zip"):
                continue
            # Only extract metadata zips; skip LaunchBox.zip and media packs
            if fname == "LaunchBox.zip":
                continue
            src = os.path.join(content_dir, fname)
            if not zipfile.is_zipfile(src):
                dbg(f"SetupTask: skipping {fname} (not a valid ZIP)")
                skipped.append(fname)
                continue
            self.signals.phase.emit(f"Extracting {fname}…")
            dbg(f"SetupTask: extracting {fname} → {self.collection_root}")
            self._extract_zip(src, self.collection_root)

        # Pass 1 — eXo/util/util*.zip and similar: extract to eXo/util/.
        # OPT*.zip are Windows-only tools; skip entirely.
        # EXT*.zip are deferred to pass 2 because they may not exist yet
        # (they are nested inside util*.zip and appear only after extraction).
        exo_dir = os.path.join(self.collection_root, "eXo")
        if not self._cancel.is_set() and os.path.isdir(util_dir):
            for fname in sorted(os.listdir(util_dir)):
                if self._cancel.is_set():
                    self.signals.cancelled.emit()
                    return
                if not fname.endswith(".zip"):
                    continue
                fupper = fname.upper()
                if fupper.startswith("OPT") or fupper.startswith("EXT"):
                    dbg(f"SetupTask: deferring/skipping {fname}")
                    continue
                src = os.path.join(util_dir, fname)
                if not zipfile.is_zipfile(src):
                    dbg(f"SetupTask: skipping {fname} (not a valid ZIP)")
                    skipped.append(fname)
                    continue
                self.signals.phase.emit(f"Extracting {fname}…")
                dbg(f"SetupTask: extracting {fname} → {util_dir}")
                self._extract_zip(src, util_dir)

        # Pass 2 — EXT*.zip: extract emulator assets (ROMs, fonts, …) to eXo/.
        # These are unpacked from util*.zip in pass 1, so the directory is
        # re-scanned here to pick them up.
        if not self._cancel.is_set() and os.path.isdir(util_dir):
            for fname in sorted(os.listdir(util_dir)):
                if self._cancel.is_set():
                    self.signals.cancelled.emit()
                    return
                if not (fname.upper().startswith("EXT") and fname.endswith(".zip")):
                    continue
                src = os.path.join(util_dir, fname)
                if not zipfile.is_zipfile(src):
                    dbg(f"SetupTask: skipping {fname} (not a valid ZIP)")
                    skipped.append(fname)
                    continue
                self.signals.phase.emit(f"Extracting {fname}…")
                dbg(f"SetupTask: extracting {fname} → {exo_dir}")
                self._extract_zip(src, exo_dir)

        if not self._cancel.is_set():
            if skipped:
                msg = (
                    "Setup complete, but the following files could not be extracted\n"
                    "(they may be incomplete downloads):\n\n"
                    + "\n".join(f"  • {f}" for f in skipped)
                )
                self.signals.finished.emit(True, msg)
            else:
                self.signals.finished.emit(True, "Setup complete.")

    def _extract_zip(self, zip_path: str, dest_dir: str) -> None:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.namelist()
            total = len(members)
            for i, member in enumerate(members):
                if self._cancel.is_set():
                    return
                if not _is_safe_zip_path(member, dest_dir):
                    dbg(f"SetupTask: skipping unsafe path: {member}")
                    continue
                zf.extract(member, dest_dir)
                self.signals.progress.emit(i + 1, total)


class LiteDownloadTask(QRunnable):
    """
    Download the Lite metadata subset of a project torrent then install it.

    Steps
    -----
    1. Parse the torrent → determine which files belong to the Lite set.
    2. Run aria2c ``--select-file=<indices>`` to fetch them into a temp dir.
    3. Extract ``Content/XO*Metadata.zip``  → collection root  (images + XML).
    4. Extract ``Content/!*metadata.zip``   → collection root  (launch scripts).
    5. Extract ``eXo/util/util*.zip``       → ``<root>/eXo/util/``  (emulator configs).
    6. Copy    ``eXo/util/unzip.exe``       → ``<root>/eXo/util/``  (Windows helper).
    """

    def __init__(
        self,
        torrent_path:    str,
        collection_root: str,
        signals:         "LiteDownloadSignals",
        collection:      Collection | None = None,
    ):
        super().__init__()
        self.torrent_path    = torrent_path
        self.collection_root = collection_root
        self.signals         = signals
        self.collection      = collection
        self._cancel         = threading.Event()
        self._proc: subprocess.Popen | None = None
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self._cancel.set()
        proc = self._proc
        if proc is not None:
            with contextlib.suppress(OSError):
                proc.terminate()

    @pyqtSlot()
    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:
            self.signals.finished.emit(False, str(exc))

    # ── internal ──────────────────────────────────────────────────────────────

    def _run(self) -> None:
        # 1. Parse torrent
        self.signals.phase.emit("Parsing torrent…")
        dbg(f"LiteDownload: parsing torrent: {self.torrent_path}")
        info = _parse_torrent(self.torrent_path)
        lite_indices = info.select_lite(self.collection)
        dbg(f"LiteDownload: torrent name={info.name!r}, {len(info.files)} files total, {len(lite_indices)} Lite")
        for f in info.files:
            if f.index in set(lite_indices):
                dbg(f"LiteDownload:   Lite file [{f.index}] {f.path}  ({f.size:,} bytes)")
        if not lite_indices:
            self.signals.finished.emit(False, "No Lite files found in torrent.")
            return

        # 2. Find aria2c
        aria2c_cmd = _aria_index.find_aria2c()
        if not aria2c_cmd:
            self.signals.finished.emit(
                False,
                "aria2c not found.\n\n"
                "Install it with:\n"
                "  macOS:  brew install aria2\n"
                "  Linux:  sudo apt install aria2  (or equivalent)",
            )
            return

        if self._cancel.is_set():
            self.signals.cancelled.emit()
            return

        # 3. Download directly into the collection's parent directory so that
        # aria2c places files at their final torrent paths
        # (<parent>/<torrent_name>/Content/… and <parent>/<torrent_name>/eXo/util/…).
        # This means pre-copied or previously downloaded zips are found by aria2c's
        # piece-hash verification and skipped, and the zips are preserved in place
        # after install rather than being discarded.
        dl_dir = os.path.dirname(os.path.normpath(self.collection_root))

        self.signals.phase.emit("Downloading Lite files…")
        self.signals.progress.emit(0, 100)

        argv = self._build_argv(aria2c_cmd, lite_indices, dl_dir)
        env  = self._make_env()

        try:
            proc = subprocess.Popen(
                argv,
                cwd=dl_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=env,
            )
            self._proc = proc
            assert proc.stdout is not None
            for line in _stream_with_timeout(proc.stdout, cancel_event=self._cancel):
                if self._cancel.is_set():
                    proc.terminate()
                    break
                pct = _parse_aria_progress(line)
                if pct is not None:
                    self.signals.progress.emit(pct, 100)
            proc.wait()
        except (OSError, subprocess.SubprocessError) as exc:
            self.signals.finished.emit(False, f"aria2c error: {exc}")
            return
        finally:
            self._proc = None

        if self._cancel.is_set():
            self.signals.cancelled.emit()
            return

        if proc.returncode != 0:
            self.signals.finished.emit(
                False,
                f"aria2c exited with code {proc.returncode}.\n"
                "Check the torrent file is valid and you have internet access.",
            )
            return

        # torrent_root resolves to collection_root since dl_dir is its parent.
        torrent_root = os.path.join(dl_dir, info.name)
        lite_paths = {f.path for f in info.files if f.index in set(lite_indices)}
        dbg(f"LiteDownload: installing from torrent_root={torrent_root}")
        dbg(f"LiteDownload: collection_root={self.collection_root}")
        self._install(torrent_root, lite_paths)

        if not self._cancel.is_set():
            self._index_collection()

    def _index_collection(self) -> None:
        """Copy the torrent into eXo/util/aria/ and generate index.txt."""
        aria_dir = os.path.join(self.collection_root, "eXo", "util", "aria")
        os.makedirs(aria_dir, exist_ok=True)

        torrent_fname = os.path.basename(self.torrent_path)
        dest_torrent = os.path.join(aria_dir, torrent_fname)

        if not (os.path.exists(dest_torrent) and os.path.samefile(self.torrent_path, dest_torrent)):
            self.signals.phase.emit("Copying torrent…")
            dbg(f"LiteDownload: copying torrent → {dest_torrent}")
            shutil.copy2(self.torrent_path, dest_torrent)

        self.signals.phase.emit("Indexing torrent…")
        index_path = os.path.join(aria_dir, "index.txt")
        try:
            count = _aria_index.build_index(dest_torrent, index_path)
            dbg(f"LiteDownload: indexed {count:,} files → {index_path}")
        except Exception as exc:
            dbg(f"LiteDownload: index generation failed: {exc}")

    def _build_argv(
        self, aria2c_cmd: str, indices: list[int], out_dir: str
    ) -> list[str]:
        argv = aria2c_cmd.split()
        argv += [
            f"--select-file={','.join(str(i) for i in indices)}",
            "--file-allocation=none",
            "--allow-overwrite=true",
            "--seed-time=0",
            f"--dir={out_dir}",
            self.torrent_path,
        ]
        return argv

    def _make_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env = augment_path_env(env)
        return env

    def _install(self, torrent_root: str, lite_paths: set[str]) -> None:
        """Extract downloaded zips into the collection root.

        The zips remain at their torrent paths (Content/ and eXo/util/) after
        extraction so that aria2c can verify and seed them on subsequent runs.
        """
        dest_util = os.path.join(self.collection_root, "eXo", "util")
        os.makedirs(dest_util, exist_ok=True)

        for rel_path in sorted(lite_paths):
            if self._cancel.is_set():
                self.signals.cancelled.emit()
                return

            src = os.path.join(torrent_root, *rel_path.split("/"))
            dbg(f"LiteDownload: processing {rel_path}")
            dbg(f"LiteDownload:   src exists={os.path.isfile(src)}: {src}")
            if not os.path.isfile(src):
                continue

            parts = rel_path.split("/")

            if parts[0] == "Content" and len(parts) == 2:
                fname = parts[1]
                if fname.endswith(".zip"):
                    if not zipfile.is_zipfile(src):
                        dbg(f"LiteDownload:   skipping {fname} (not a valid ZIP)")
                        continue
                    self.signals.phase.emit(f"Extracting {fname}…")
                    dbg(f"LiteDownload:   extracting {fname} → {self.collection_root}")
                    self._extract_zip(src, self.collection_root)

            elif parts[0] == "eXo" and len(parts) >= 3 and parts[1] == "util":
                fname = parts[-1]
                if fname.endswith(".zip"):
                    if not zipfile.is_zipfile(src):
                        dbg(f"LiteDownload:   skipping {fname} (not a valid ZIP)")
                        continue
                    self.signals.phase.emit(f"Extracting {fname}…")
                    dbg(f"LiteDownload:   extracting {fname} → {dest_util}")
                    self._extract_zip(src, dest_util)
                else:
                    dest = os.path.join(dest_util, fname)
                    if not (os.path.exists(dest) and os.path.samefile(src, dest)):
                        dbg(f"LiteDownload:   copying {fname} → {dest_util}")
                        shutil.copy2(src, dest)

        # Second pass — EXT*.zip: emulator assets (ROMs, fonts, …) nested
        # inside util*.zip are only present in dest_util after the loop above.
        # Extract them to eXo/ so paths like emulators/GSPlus/ROM1 resolve
        # relative to the collection's eXo/ directory.
        dest_exo = os.path.join(self.collection_root, "eXo")
        if not self._cancel.is_set() and os.path.isdir(dest_util):
            for fname in sorted(os.listdir(dest_util)):
                if self._cancel.is_set():
                    self.signals.cancelled.emit()
                    return
                if not (fname.upper().startswith("EXT") and fname.endswith(".zip")):
                    continue
                src = os.path.join(dest_util, fname)
                if not zipfile.is_zipfile(src):
                    continue
                self.signals.phase.emit(f"Extracting {fname}…")
                dbg(f"LiteDownload:   extracting {fname} → {dest_exo}")
                self._extract_zip(src, dest_exo)

        if not self._cancel.is_set():
            self.signals.finished.emit(True, "Lite download complete.")

    def _extract_zip(self, zip_path: str, dest_dir: str) -> None:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.namelist()
            total = len(members)
            for i, member in enumerate(members):
                if self._cancel.is_set():
                    return
                if not _is_safe_zip_path(member, dest_dir):
                    dbg(f"LiteDownload: skipping unsafe path: {member}")
                    continue
                zf.extract(member, dest_dir)
                self.signals.progress.emit(i + 1, total)
