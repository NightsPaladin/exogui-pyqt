"""Launcher — manages launching and installing eXo collection games."""

import os
import re

from PyQt6.QtCore import QObject, QThreadPool, pyqtSignal

from core.as_collection import as_collection
from core.collections import Collection
from core.launcher.fetch import FetchTask, LiteDownloadTask, SetupTask
from core.launcher.signals import (
    FetchSignals,
    InstallSignals,
    LaunchSignals,
    LiteDownloadSignals,
)
from core.launcher.tasks import InstallTask, LaunchTask, NativeLaunchTask, UninstallTask
from core.project import ProjectConfig


class Launcher(QObject):
    """
    Manages launching and installing eXo collection games.

    Parameters
    ----------
    root : str
        Absolute path to the collection root.
    config : ProjectConfig or Collection, optional
        Describes the collection's path layout.  Accepts a ProjectConfig or a
        Collection instance (core/collections/); defaults to eXoDOS.
    zip_source_path : str, optional
        Path to a local/network directory containing game ZIP files.  Used as
        the first acquisition source in Lite mode before falling back to the
        project torrent.
    """

    # Re-exported signals for convenience
    launch_started     = pyqtSignal(str)
    launch_finished    = pyqtSignal(str, int)
    launch_error       = pyqtSignal(str, str)
    install_progress   = pyqtSignal(str, int, int)
    install_finished   = pyqtSignal(str, bool, str)
    uninstall_finished = pyqtSignal(str, bool, str)  # game_id, success, message
    fetch_phase        = pyqtSignal(str, str)        # game_id, phase label
    fetch_progress     = pyqtSignal(str, int, int)   # game_id, current, total
    fetch_finished     = pyqtSignal(str, bool, str)  # game_id, success, message
    fetch_cancelled    = pyqtSignal(str)             # game_id
    lite_phase         = pyqtSignal(str)             # phase description
    lite_progress      = pyqtSignal(int, int)        # current, total
    lite_finished      = pyqtSignal(bool, str)       # success, message
    lite_cancelled     = pyqtSignal()

    def __init__(self, root: str, config: ProjectConfig | Collection | None = None,
                 zip_source_path: str = "",
                 torrent_path: str = "",
                 emulators: dict[str, str] | None = None,
                 scaling_mode: str = "",
                 parent=None):
        super().__init__(parent)
        self.root             = root
        self._collection      = as_collection(config)
        self._config          = self._collection.config
        self._zip_source_path = zip_source_path
        self._torrent_path    = torrent_path
        self._emulators       = dict(emulators) if emulators else {}
        self._scaling_mode    = scaling_mode
        pool = QThreadPool.globalInstance()
        assert pool is not None
        self._pool: QThreadPool = pool
        self._active_fetch_task: FetchTask | None = None

        self._launch_signals = LaunchSignals()
        self._launch_signals.started.connect(self.launch_started)
        self._launch_signals.finished.connect(self.launch_finished)
        self._launch_signals.error.connect(self.launch_error)

        self._install_signals = InstallSignals()
        self._install_signals.progress.connect(self.install_progress)
        self._install_signals.finished.connect(self.install_finished)

        self._uninstall_signals = InstallSignals()
        self._uninstall_signals.finished.connect(self.uninstall_finished)

        self._fetch_signals = FetchSignals()
        self._fetch_signals.phase_changed.connect(self.fetch_phase)
        self._fetch_signals.progress.connect(self.fetch_progress)
        self._fetch_signals.finished.connect(self.fetch_finished)
        self._fetch_signals.finished.connect(self._clear_fetch_task)
        self._fetch_signals.cancelled.connect(self.fetch_cancelled)
        self._fetch_signals.cancelled.connect(self._clear_fetch_task)

        self._lite_signals = LiteDownloadSignals()
        self._lite_signals.phase.connect(self.lite_phase)
        self._lite_signals.progress.connect(self.lite_progress)
        self._lite_signals.finished.connect(self.lite_finished)
        self._lite_signals.finished.connect(self._clear_lite_task)
        self._lite_signals.cancelled.connect(self.lite_cancelled)
        self._lite_signals.cancelled.connect(self._clear_lite_task)
        self._active_lite_task: LiteDownloadTask | SetupTask | None = None

    def _clear_fetch_task(self, *_) -> None:
        self._active_fetch_task = None

    def _clear_lite_task(self, *_) -> None:
        self._active_lite_task = None

    # ── public ────────────────────────────────────────────────────────────────

    def launch(self, game, variant: str = "", launch_variant=None) -> bool:
        """
        Launch *game* on macOS / Linux.

        *launch_variant* (a ``LaunchVariant`` from game_library) is the choice
        made by the user in the pre-launch dialog.  When provided it overrides
        the default conf or engine selection.

        *variant* is the platform subdirectory name for multi-platform ScummVM
        games (e.g. "Blue's ABC Time (Windows)"); pass "" to auto-detect.

        For supported collection types (eXoDOS, eXoWin3x, eXoScummVM,
        eXoAppleIIGS) the emulator argv is built directly in Python via the
        collection's build_launch_argv, bypassing all shell scripts.  Other
        collection types fall back to launch_helper.sh.

        Returns False if the launch cannot be started.
        """
        if self._collection.can_native_launch:
            argv, err = self._collection.build_launch_argv(
                self.root, game, self._emulators, variant,
                launch_variant=launch_variant,
                scaling_mode=self._scaling_mode,
            )
            if argv is None:
                self.launch_error.emit(game.id, err or f"Cannot launch '{game.title}'.")
                return False
            cwd = self._collection.launch_cwd(self.root)
            native_task = NativeLaunchTask(
                game.id, argv, cwd, self._launch_signals, emulators=self._emulators
            )
            self._pool.start(native_task)
            return True

        # Fall back to shell helper for unsupported collection types
        gamedir, gamename = self._find_gamedir_and_name(game)
        if not gamedir:
            self.launch_error.emit(game.id, f"Game folder not found for '{game.title}'")
            return False

        helper = os.path.join(self.root, "eXo", "util", "launch_helper.sh")
        if not os.path.isfile(helper):
            self.launch_error.emit(game.id, "launch_helper.sh not found")
            return False
        helper_task = LaunchTask(game.id, helper, gamedir, gamename, self._launch_signals,
                                 emulators=self._emulators)
        self._pool.start(helper_task)
        return True

    def install(self, game) -> bool:
        """
        Extract the game's ZIP archive into the project's game data directory.

        Returns False if the ZIP cannot be found.
        """
        zip_path, expected_name = self._find_zip(game)
        if not zip_path:
            data_dir = self._config.game_data_subdir
            if expected_name:
                msg = (f"ZIP not found: '{expected_name}.zip'\n\n"
                       f"Expected in: {data_dir}/\n"
                       f"(Looked up from game folder name, not XML title '{game.title}')")
            else:
                msg = (f"Cannot determine ZIP filename for '{game.title}'.\n\n"
                       f"No launch script found in the game folder — "
                       f"the folder may be missing or incorrectly named.")
            self.install_finished.emit(game.id, False, msg)
            return False

        # ZIPs contain a <gamedir>/ prefix (e.g. dune2/DUNE2.EXE).
        # Extract to the project's game_data_subdir so data lands at
        # <game_data_subdir>/<gamedir>/ — where the launch scripts expect it.
        dest_dir = self._config.abs_game_data(self.root)

        extra_zip = ""
        if self._config.gamedata_content_subdir and expected_name:
            gd_dir = os.path.join(self.root, *self._config.gamedata_content_subdir.split("/"))
            candidate = os.path.join(gd_dir, expected_name + ".zip")
            if os.path.isfile(candidate):
                extra_zip = candidate

        task = InstallTask(game.id, zip_path, dest_dir, self._install_signals,
                           extra_zip_path=extra_zip,
                           extra_extract_dir=self.root)
        self._pool.start(task)
        return True

    def uninstall(self, game) -> bool:
        """
        Remove the game's extracted directory from the project's game data directory.

        The removed path is <game_data_subdir>/<game.game_dir>, e.g.
        eXo/eXoDOS/<game_dir> or eXo/eXoWin3x/<game_dir>.
        Returns False if the directory does not exist.
        """
        game_dir = os.path.join(self._config.abs_game_data(self.root), game.game_dir)
        if not os.path.isdir(game_dir):
            self.uninstall_finished.emit(
                game.id, False,
                f"Game directory not found:\n{game_dir}"
            )
            return False
        task = UninstallTask(game.id, game_dir, self._uninstall_signals)
        self._pool.start(task)
        return True

    def fetch(self, game) -> bool:
        """
        Acquire a game's ZIP (via local source or torrent) and extract it.

        This is the Lite-mode counterpart to ``install()``: called when the
        game's ZIP is not present on disk.  Returns False if we cannot
        determine the game name (no launch script found).
        """
        gamename = getattr(game, "gamename", "") or self._find_gamedir_and_name(game)[1]
        if not gamename:
            self.fetch_finished.emit(
                game.id, False,
                f"Cannot determine ZIP filename for '{game.title}'.\n\n"
                "No launch script found in the game folder."
            )
            return False

        dest_dir = self._config.abs_game_data(self.root)

        # Resolve effective game ZIP source: if the user pointed to a collection
        # root (e.g. /Volumes/BigDrive/eXoDOS), descend into game_data_subdir
        # (e.g. eXo/eXoDOS/) where the ZIPs actually live.
        # If they pointed directly at a flat directory of ZIPs, use it as-is.
        effective_source = self._zip_source_path
        gamedata_source_path = ""
        if effective_source:
            subdir = self._config.abs_game_data(effective_source)
            if os.path.isdir(subdir):
                effective_source = subdir
            # Resolve GameData extras source from the same collection root.
            if self._config.gamedata_content_subdir:
                gd_candidate = os.path.join(
                    self._zip_source_path,
                    *self._config.gamedata_content_subdir.split("/"),
                )
                if os.path.isdir(gd_candidate):
                    gamedata_source_path = gd_candidate

        # Use the user-configured torrent path; fall back to the in-collection path.
        effective_torrent = self._torrent_path or self._config.torrent_path(self.root)

        gamedata_zip_dir = ""
        if self._config.gamedata_content_subdir:
            gamedata_zip_dir = os.path.join(
                self.root, *self._config.gamedata_content_subdir.split("/")
            )

        task = FetchTask(
            game_id              = game.id,
            gamename             = gamename,
            zip_dest_dir         = dest_dir,
            extract_dir          = dest_dir,
            aria_index_path      = self._config.aria_index_path(self.root),
            torrent_path         = effective_torrent,
            zip_source_path      = effective_source,
            gamedata_zip_dir     = gamedata_zip_dir,
            gamedata_extract_dir = self.root,
            gamedata_source_path = gamedata_source_path,
            signals              = self._fetch_signals,
        )
        self._active_fetch_task = task
        self._pool.start(task)
        return True

    def cancel_fetch(self) -> None:
        """Cancel the currently active fetch task, if any."""
        if self._active_fetch_task is not None:
            self._active_fetch_task.cancel()

    def download_lite(self, torrent_path: str) -> bool:
        """
        Download the Lite metadata subset for this project and install it.

        Uses aria2c ``--select-file`` to fetch only the XML database, artwork,
        launch scripts, and utility files from the project torrent — skipping
        game ZIPs and optional media packs.

        Returns False immediately if a Lite download is already in progress.
        Progress and completion are reported via ``lite_phase``, ``lite_progress``,
        ``lite_finished``, and ``lite_cancelled`` signals.
        """
        if self._active_lite_task is not None:
            return False

        task = LiteDownloadTask(
            torrent_path=torrent_path,
            collection_root=self.root,
            signals=self._lite_signals,
            collection=self._collection,
        )
        self._active_lite_task = task
        self._pool.start(task)
        return True

    @property
    def is_lite_downloading(self) -> bool:
        """True while a Lite download or setup task is in progress."""
        return self._active_lite_task is not None

    def cancel_lite(self) -> None:
        """Cancel the currently active Lite download, if any."""
        if self._active_lite_task is not None:
            self._active_lite_task.cancel()

    def setup_collection(self) -> bool:
        """
        Extract Content/*.zip files into the collection root (setup equivalent
        of the Windows setup .bat).  Returns False if already in progress.
        Progress is reported via the same lite_* signals as download_lite().
        """
        if self._active_lite_task is not None:
            return False
        task = SetupTask(
            collection_root=self.root,
            signals=self._lite_signals,
        )
        self._active_lite_task = task
        self._pool.start(task)
        return True

    # ── private ───────────────────────────────────────────────────────────────

    def _find_gamedir_and_name(self, game) -> tuple[str, str]:
        """
        Return (gamedir_short, gamename_without_ext) or ('', '').

        gamedir  — the short folder name under !dos/ (e.g. 'dune2')
        gamename — the script stem including year (e.g. 'Dune 2 - The Building of a Dynasty (1992)')
        """
        if not game.game_dir:
            return "", ""

        game_folder = os.path.join(self._config.abs_scripts(self.root), game.game_dir)
        if not os.path.isdir(game_folder):
            return "", ""

        # Year may be partial in some collections, e.g. "(19xx)" or "(198x)".
        year_pattern = re.compile(r"\((?:\d{4}|[12]\d\d?x{1,2})\)\.(bsh|msh|command|sh|bat)$")
        for fname in sorted(os.listdir(game_folder)):
            if fname.startswith("._"):          # skip macOS AppleDouble metadata
                continue
            if year_pattern.search(fname):
                gamename = os.path.splitext(fname)[0]   # strip extension
                return game.game_dir, gamename

        return "", ""

    def _find_zip(self, game) -> tuple[str | None, str]:
        """Return (zip_path, expected_name) where zip_path is None if not found.

        expected_name is the stem (no extension) used to look up the ZIP, e.g.
        'Dune 2 - The Building of a Dynasty (1992)'.  It is '' if we couldn't
        even determine a name (no launch script in game folder).

        The ZIP is named '<Title> (Year).zip' and lives in eXo/eXoDOS/.
        The same '<Title> (Year)' string appears as the launch-script filename
        in eXo/eXoDOS/!dos/<gamedir>/ (.bsh on Linux-patched collections,
        .bat on Windows-only collections such as eXoIF).
        Prefer game.gamename — resolved by GameLibrary against the actual
        script files, covering all year formats — and fall back to scanning
        the game folder.  This avoids mismatches between the XML title and
        the ZIP filename (e.g. XML: 'Dune II: The Building of a Dynasty' vs
                ZIP: 'Dune 2 - The Building of a Dynasty (1992).zip').
        """
        gamename = getattr(game, "gamename", "") or self._find_gamedir_and_name(game)[1]
        if not gamename:
            return None, ""
        zip_path = os.path.join(self._config.abs_game_data(self.root), gamename + ".zip")
        return (zip_path if os.path.isfile(zip_path) else None), gamename
