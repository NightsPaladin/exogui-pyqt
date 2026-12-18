"""MainWindow — main application window (multi-project aware)."""

import json
import os
import shutil
import sys
from typing import Optional

from PyQt6.QtCore import QByteArray, QSettings, Qt, QTimer, pyqtSlot
from PyQt6.QtGui import QAction, QActionGroup, QFont, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStatusBar,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from core.collections.base import Collection
from core.favorites import FavoritesStore
from core.game_library import Game, GameLibrary, LaunchVariant
from core.image_cache import ImageCache
from core.launcher import Launcher
from core.project import ALL_PROJECTS, ProjectConfig, get_project
from gui import themes, ui_scale
from gui.game_detail import GameDetailPanel
from gui.game_list import GameListPanel
from gui.launch_variant_dialog import LaunchVariantDialog
from gui.main_window.loading import LoadingWidget, _LibraryLoaderThread
from gui.main_window.projects import (
    SettingsDialog,
    _AddProjectDialog,
    _EmulatorConfigRow,
    _from_stored_path,
    _load_emulators_from_settings,
    _ProjectRow,
    _read_bool_setting,
    _to_stored_path,
)
from gui.media_pack_dialog import MediaPackImportDialog
from gui.pin_dialog import (
    PinEntryDialog,
    PinSetupDialog,
    clear_pin,
    has_pin,
    is_first_launch,
    is_session_unlocked,
    mark_first_launch_done,
    set_pin,
    unlock_session,
)

# Directory that contains the exogui-pyqt/ package (i.e. the drive root layout).
# All project/ZIP-source paths are stored relative to this so the app is
# portable when the entire drive is remounted at a different path.
_APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

APP_NAME     = "eXoGUI"
APP_VERSION  = "0.3.0"
WINDOW_W     = 1280
WINDOW_H     = 800


class MainWindow(QMainWindow):
    def __init__(self, fallback_root: str = ""):
        super().__init__()
        _settings_path = os.path.join(_APP_DIR, "exogui.ini")
        self._settings = QSettings(_settings_path, QSettings.Format.IniFormat)

        # Migrate old single-project settings if needed
        self._migrate_settings(fallback_root)

        # Load projects list
        raw = self._settings.value("projects", "[]")
        try:
            self._projects: list[dict] = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            self._projects = []

        # Pick active project id
        default_id = self._projects[0]["id"] if self._projects else ""
        self._active_id: str = self._settings.value("active_project", default_id)
        if not any(p["id"] == self._active_id for p in self._projects):
            self._active_id = default_id

        try:
            _fav_raw = self._settings.value("favorites", "{}")
            _fav_data = json.loads(_fav_raw) if _fav_raw else {}
        except (json.JSONDecodeError, TypeError):
            _fav_data = {}
        self._favorites_store = FavoritesStore(_fav_data)
        self._libraries: dict[str, GameLibrary] = {}
        self._launchers: dict[str, Launcher]    = {}
        self._setup_already_offered: set[str]   = set()

        self.setWindowTitle(f"{APP_NAME} (Qt)")
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        # At large UI scale factors the logical desktop can be smaller than
        # the default window size, so cap it to what the screen offers.
        _scr = app.primaryScreen()
        if _scr is not None:
            avail = _scr.availableGeometry()
            self.resize(min(WINDOW_W, avail.width()), min(WINDOW_H, avail.height()))
        else:
            self.resize(WINDOW_W, WINDOW_H)

        saved_theme = self._settings.value("theme", "System")
        themes.set_theme(saved_theme, app)

        geom: QByteArray | None = self._settings.value("window/geometry")
        if geom:
            self.restoreGeometry(geom)

        self._cache = ImageCache(max_size=600)

        self._loading = LoadingWidget(self)
        self.setCentralWidget(self._loading)

        self._build_menu()
        self._build_status_bar()

        QTimer.singleShot(0,   self._check_first_launch)
        QTimer.singleShot(100, self._load_active_project)

        # Quit menu/Cmd+Q calls QApplication.quit without ever reaching
        # closeEvent, so reap loader threads here too (running QThreads abort()).
        app.aboutToQuit.connect(self.stop_background_loads)

    def _check_first_launch(self) -> None:
        if not is_first_launch(self._settings):
            return
        mark_first_launch_done(self._settings)
        ans = QMessageBox.question(
            self, "Set Up Parental Controls",
            "eXoGUI defaults to family-friendly titles only.\n\n"
            "Would you like to set a 4-digit PIN to protect the\n"
            "adult-content setting? Children won't be able to enable\n"
            "adult titles without this PIN.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            dlg = PinSetupDialog(self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                set_pin(self._settings, dlg.pin)
                unlock_session()

    # ── settings migration ────────────────────────────────────────────────────

    def _migrate_settings(self, fallback_root: str = "") -> None:
        """Migrate old single-project (exodos_root) settings to new format."""
        if self._settings.value("projects") is not None:
            return
        old_root = self._settings.value("exodos_root", fallback_root)
        if old_root:
            projects = [{"id": "exodos", "root": old_root}]
            self._settings.setValue("projects",       json.dumps(projects))
            self._settings.setValue("active_project", "exodos")
            self._settings.remove("exodos_root")
            self._settings.remove("xml_mode")
        else:
            self._settings.setValue("projects", "[]")

    # ── project helpers ───────────────────────────────────────────────────────

    def _project_entry(self, project_id: str) -> tuple[Collection | None, str]:
        """Return ``(Collection, root)`` for a project id, or ``(None, "")``."""
        for p in self._projects:
            if p["id"] == project_id:
                return get_project(project_id), _from_stored_path(p.get("root", ""))
        return None, ""

    def _require_project_entry(self, project_id: str) -> tuple[Collection, str] | None:
        """Return a fully configured project entry, or ``None`` when incomplete."""
        cfg, root = self._project_entry(project_id)
        if not cfg or not root:
            return None
        return cfg, root

    def _make_library(self, project_id: str) -> GameLibrary | None:
        entry = self._require_project_entry(project_id)
        if entry is None:
            return None
        cfg, root = entry
        show_mature = _read_bool_setting(
            self._settings, f"project_{project_id}/show_mature"
        )
        if show_mature or "family" not in cfg.xml_variants:
            xml_mode = "auto"
        elif os.path.exists(cfg.xml_path(root, "family")):
            xml_mode = "family"
        else:
            xml_mode = "auto"
        return GameLibrary(root, xml_mode=xml_mode, config=cfg)

    def _make_launcher(self, project_id: str) -> Launcher | None:
        entry = self._require_project_entry(project_id)
        if entry is None:
            return None
        cfg, root = entry
        zip_source = _from_stored_path(
            self._settings.value(f"project_{project_id}/zip_source_path", "")
        )
        torrent_path = _from_stored_path(
            self._settings.value(f"project_{project_id}/torrent_path", "")
        )
        emulators = _load_emulators_from_settings(self._settings)
        scaling = self._settings.value("scummvm/scaling_mode", type=str, defaultValue="")
        return Launcher(root, config=cfg, zip_source_path=zip_source,
                        torrent_path=torrent_path,
                        emulators=emulators,
                        scaling_mode=scaling, parent=self)

    def _connect_launcher(self, launcher: Launcher) -> None:
        launcher.launch_started.connect(self._on_launch_started)
        launcher.launch_finished.connect(self._on_launch_finished)
        launcher.launch_error.connect(self._on_launch_error)
        launcher.install_progress.connect(self._on_install_progress)
        launcher.install_finished.connect(self._on_install_finished)
        launcher.uninstall_finished.connect(self._on_uninstall_finished)
        launcher.fetch_phase.connect(self._on_fetch_phase)
        launcher.fetch_progress.connect(self._on_fetch_progress)
        launcher.fetch_finished.connect(self._on_fetch_finished)
        launcher.fetch_cancelled.connect(self._on_fetch_cancelled)
        launcher.lite_phase.connect(self._on_lite_phase)
        launcher.lite_progress.connect(self._on_lite_progress)
        launcher.lite_finished.connect(self._on_lite_finished)
        launcher.lite_cancelled.connect(self._on_lite_cancelled)

    def _torrent_path_for(self, project_id: str) -> str:
        """Return the configured torrent file path for a project, resolved to absolute."""
        return _from_stored_path(
            self._settings.value(f"project_{project_id}/torrent_path", "")
        )

    @property
    def _library(self) -> GameLibrary | None:
        return self._libraries.get(self._active_id)

    @property
    def _launcher(self) -> Launcher | None:
        return self._launchers.get(self._active_id)

    # ── library loading ───────────────────────────────────────────────────────

    def _load_active_project(self) -> None:
        if not self._projects:
            self._show_no_project_ui()
            return

        if not self._active_id:
            self._active_id = self._projects[0]["id"]

        cfg, _ = self._project_entry(self._active_id)
        display = cfg.display_name if cfg else self._active_id
        self._loading.set_label(f"Loading {display}…")
        self._loading.set_status("Parsing catalogue…")

        lib = self._make_library(self._active_id)
        if lib is None:
            QMessageBox.critical(
                self, "No project configured",
                "Could not find a valid project root. Open Settings to configure."
            )
            self._show_no_project_ui()
            return

        # Offer to extract Content/*.zip if present but not yet unpacked.
        # _setup_already_offered prevents re-prompting if setup fails (e.g. all
        # ZIPs are partial downloads); once offered we skip the dialog on retry.
        entry = self._require_project_entry(self._active_id)
        if (entry is not None
                and self._active_id not in self._setup_already_offered
                and entry[0].needs_content_setup(entry[1])):
            cfg, root = entry
            self._setup_already_offered.add(self._active_id)
            ans = QMessageBox.question(
                self,
                f"Set up {cfg.display_name}?",
                f"{cfg.display_name} has content archives that haven't been extracted yet.\n\n"
                "Extract them now? This sets up images, the game catalogue, and "
                "launch scripts (equivalent to the Windows setup script).",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                launcher = self._make_launcher(self._active_id)
                if launcher:
                    self._connect_launcher(launcher)
                    self._launchers[self._active_id] = launcher
                    launcher.setup_collection()
                    # After setup completes, _on_lite_finished will reload.
                    return

        self._loader = _LibraryLoaderThread(lib, self._active_id, parent=self)
        self._loader.loaded.connect(self._on_library_loaded)
        self._loader.load_error.connect(self._on_library_load_error)
        self._loader.loaded.connect(self._loader.deleteLater)
        self._loader.load_error.connect(self._loader.deleteLater)
        self._loader.start()

    def _show_no_project_ui(self) -> None:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl = QLabel("No eXo project configured.\nOpen Settings to add a project.")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("font-size:16px;")
        btn = QPushButton("Open Settings…")
        btn.setFixedWidth(160)
        btn.clicked.connect(self._open_settings)
        layout.addWidget(lbl)
        layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignCenter)
        self.setCentralWidget(w)
        # On first launch auto-open Settings so the user doesn't see a blank screen.
        QTimer.singleShot(200, self._open_settings)

    # ── library load callbacks ────────────────────────────────────────────────

    @pyqtSlot(object, str)
    def _on_library_loaded(self, lib, project_id: str) -> None:
        self._libraries[project_id] = lib
        launcher = self._make_launcher(project_id)
        if launcher:
            self._connect_launcher(launcher)
            self._launchers[project_id] = launcher

        if project_id != self._active_id:
            return  # user switched away while loading; result is cached for later

        if getattr(self, "_list_panel", None) is not None:
            self._activate_project(project_id)
            return

        self._loading.set_status(f"Loaded {len(lib.games):,} games.")
        self._build_main_ui()

    @pyqtSlot(str, str)
    def _on_library_load_error(self, msg: str, project_id: str) -> None:
        if project_id != self._active_id:
            return
        self._ensure_main_skeleton()
        self._show_no_library_ui(project_id, msg)

    def _show_no_library_ui(self, project_id: str, msg: str = "") -> None:
        """Show the 'no library' state with options to fix or run a Lite download."""
        entry = self._require_project_entry(project_id)
        cfg, root = entry if entry is not None else (None, "")
        display = cfg.display_name if cfg else project_id

        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(12)

        if msg:
            err_text = (
                f"Could not load {display} catalogue:\n{msg}\n\n"
                f"Root path: {root or '(not set)'}"
            )
        else:
            err_text = f"No library found for {display}.\nRoot path: {root or '(not set)'}"
        err_lbl = QLabel(err_text)
        err_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        err_lbl.setStyleSheet("font-size:14px;")
        err_lbl.setWordWrap(True)
        layout.addWidget(err_lbl)

        settings_btn = QPushButton("Open Settings…")
        settings_btn.setFixedWidth(180)
        settings_btn.clicked.connect(self._open_settings)
        layout.addWidget(settings_btn, 0, Qt.AlignmentFlag.AlignCenter)

        torrent_path = self._torrent_path_for(project_id)
        if torrent_path and os.path.isfile(torrent_path):
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setFixedWidth(320)
            layout.addWidget(sep, 0, Qt.AlignmentFlag.AlignCenter)

            lite_lbl = QLabel(
                "Download the metadata subset (images, XML database, launch scripts)\n"
                "without the full game ZIPs using the configured torrent file:"
            )
            lite_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lite_lbl.setStyleSheet("font-size:13px; color:gray;")
            lite_lbl.setWordWrap(True)
            layout.addWidget(lite_lbl)

            lite_btn = QPushButton(f"Download Lite metadata for {display}…")
            lite_btn.setFixedWidth(320)
            lite_btn.clicked.connect(lambda: self._start_lite_download(project_id))
            layout.addWidget(lite_btn, 0, Qt.AlignmentFlag.AlignCenter)

        self._set_content_page(w)

    def _start_lite_download(self, project_id: str) -> None:
        """Begin a Lite metadata download for the given project."""
        torrent_path = self._torrent_path_for(project_id)
        if not torrent_path or not os.path.isfile(torrent_path):
            QMessageBox.warning(
                self, "No torrent configured",
                "No torrent file found for this project.\n"
                "Open Settings and set the Torrent path.",
            )
            return

        if project_id not in self._launchers:
            launcher = self._make_launcher(project_id)
            if launcher is None:
                QMessageBox.critical(
                    self, "Error",
                    "Could not create a launcher for this project.\n"
                    "Check that the project root path is configured.",
                )
                return
            self._connect_launcher(launcher)
            self._launchers[project_id] = launcher

        self._lite_project_id = project_id
        self._show_lite_progress_ui(project_id)
        if not self._launchers[project_id].download_lite(torrent_path):
            QMessageBox.warning(
                self, "Already running",
                "A Lite download is already in progress.",
            )

    def _show_lite_progress_ui(self, project_id: str) -> None:
        """Replace the central widget with the Lite download progress panel."""
        cfg = get_project(project_id)
        display = cfg.display_name if cfg else project_id

        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)

        title = QLabel(f"Downloading {display} Lite metadata…")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size:16px; font-weight:bold;")
        layout.addWidget(title)

        self._lite_phase_label = QLabel("Starting…")
        self._lite_phase_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lite_phase_label.setStyleSheet("font-size:13px; color:gray;")
        layout.addWidget(self._lite_phase_label)

        self._lite_bar = QProgressBar()
        self._lite_bar.setRange(0, 0)
        self._lite_bar.setFixedWidth(420)
        layout.addWidget(self._lite_bar, 0, Qt.AlignmentFlag.AlignCenter)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedWidth(120)
        cancel_btn.clicked.connect(self._cancel_lite_download)
        layout.addWidget(cancel_btn, 0, Qt.AlignmentFlag.AlignCenter)

        self._set_content_page(w)

    def _cancel_lite_download(self) -> None:
        launcher = self._launchers.get(getattr(self, "_lite_project_id", ""))
        if launcher:
            launcher.cancel_lite()
        self._set_status("Cancelling Lite download…")

    def _set_content_page(self, widget: QWidget) -> None:
        """Swap the content area (below the tab bar) without touching the tab bar.

        If _page_container exists (main UI built), replaces its contents in-place
        so the tab bar is preserved.  Before the main UI is built, falls back to
        setCentralWidget so the initial loading/error states still work.
        """
        page_container = getattr(self, "_page_container", None)
        if page_container is not None:
            layout = page_container.layout()
            assert layout is not None
            while layout.count():
                item = layout.takeAt(0)
                if item is None:
                    break
                old = item.widget()
                if old is not None:
                    old.hide()
                    old.setParent(None)   # orphan without deleting
            # Clear refs to child widgets of the outgoing page so signal
            # callbacks don't call into deleted C++ objects.
            for _attr in ("_lite_bar", "_lite_phase_label"):
                if getattr(self, _attr, None) is not None:
                    delattr(self, _attr)
            layout.addWidget(widget)
            widget.show()
        else:
            self.setCentralWidget(widget)

    def _activate_project(self, project_id: str) -> None:
        """Update the existing UI to display a newly loaded (or cached) project."""
        lib = self._libraries[project_id]
        _, root = self._project_entry(project_id)
        self._detail_panel._fallback = os.path.join(root, "eXo", "util", "exodos.png")
        self._list_panel.set_library(lib)
        self._list_panel.set_favorites(self._favorites_store.get_set(project_id))
        self._restore_project_ui_state(project_id)
        total     = len(lib.games)
        installed = len(lib.filter_installed())
        cfg  = get_project(project_id)
        name = cfg.display_name if cfg else project_id
        self._set_status(f"{name}: {total:,} games  ·  {installed:,} installed")
        self._set_content_page(self._splitter)



    def _ensure_main_skeleton(self) -> None:
        """Build tab bar + _page_container if not yet built.

        Safe to call multiple times; subsequent calls are no-ops.
        Separated from _build_main_ui so the skeleton exists even when the
        first library load fails — otherwise the tab bar never appears.
        """
        if hasattr(self, "_page_container"):
            return

        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._project_tabs = QTabBar()
        self._project_tabs.setExpanding(False)
        # Nav tabs are the largest window chrome (15px vs list 12 / search 13 /
        # status 12); setFont keeps the native macOS tab look that a QSS rule
        # would replace.
        _tab_font = QFont(self._project_tabs.font())
        _tab_font.setPointSize(15)
        self._project_tabs.setFont(_tab_font)
        for p in self._projects:
            pcfg = get_project(p["id"])
            label = pcfg.display_name if pcfg else p["id"]
            self._project_tabs.addTab(label)
        active_idx = next(
            (i for i, p in enumerate(self._projects) if p["id"] == self._active_id), 0
        )
        self._project_tabs.setCurrentIndex(active_idx)
        self._project_tabs.currentChanged.connect(self._on_tab_changed)
        if len(self._projects) > 1:
            outer.addWidget(self._project_tabs)

        # _page_container holds the swappable content area (splitter,
        # no-library message, progress panel, etc.).  It sits below the tab
        # bar so that swapping pages never destroys the tab bar.
        self._page_container = QWidget()
        pc_layout = QVBoxLayout(self._page_container)
        pc_layout.setContentsMargins(0, 0, 0, 0)
        pc_layout.setSpacing(0)
        outer.addWidget(self._page_container)
        self.setCentralWidget(central)

    def _build_main_ui(self) -> None:
        lib = self._library
        if lib is None:
            self._show_no_project_ui()
            return
        _, root = self._project_entry(self._active_id)

        self._ensure_main_skeleton()

        # ── Splitter with list + detail ───────────────────────────────────
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setHandleWidth(2)

        self._list_panel   = GameListPanel(lib, self._cache, root)
        self._detail_panel = GameDetailPanel(self._cache, root)
        self._detail_panel.set_autoplay(
            _read_bool_setting(self._settings, "music_autoplay")
        )

        self._list_panel.game_selected.connect(self._on_game_selected)
        self._list_panel.favorite_toggled.connect(self._on_favorite_toggled)
        self._detail_panel.play_requested.connect(self._on_play_requested)
        self._detail_panel.install_requested.connect(self._on_install_requested)
        self._detail_panel.uninstall_requested.connect(self._on_uninstall_requested)
        self._detail_panel.cancel_requested.connect(self._on_cancel_requested)
        self._detail_panel.favorite_toggled.connect(self._on_favorite_toggled)

        self._list_panel.set_favorites(
            self._favorites_store.get_set(self._active_id)
        )

        self._splitter.addWidget(self._list_panel)
        self._splitter.addWidget(self._detail_panel)

        saved_split: QByteArray | None = self._settings.value("window/splitter")
        if saved_split:
            self._splitter.restoreState(saved_split)
        else:
            w = self.width() or WINDOW_W
            self._splitter.setSizes([w // 2, w // 2])

        self._set_content_page(self._splitter)

        if lib:
            total = len(lib.games)
            installed = len(lib.filter_installed())
            cfg = get_project(self._active_id)
            name = cfg.display_name if cfg else self._active_id
            self._set_status(f"{name}: {total:,} games  ·  {installed:,} installed")

        self._restore_project_ui_state(self._active_id)

    # ── project switching ─────────────────────────────────────────────────────

    def _save_project_ui_state(self, project_id: str) -> None:
        if not project_id or not hasattr(self, "_list_panel"):
            return
        state = self._list_panel.get_state()
        self._settings.setValue(f"project_{project_id}/ui_state", json.dumps(state))

    def _restore_project_ui_state(self, project_id: str) -> None:
        if not hasattr(self, "_list_panel"):
            return
        raw = self._settings.value(f"project_{project_id}/ui_state", "{}")
        try:
            state = json.loads(raw) if raw else {}
        except (json.JSONDecodeError, TypeError):
            state = {}
        self._list_panel.restore_state(state)

    @pyqtSlot(int)
    def _on_tab_changed(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._projects):
            return
        project_id = self._projects[idx]["id"]
        if project_id != self._active_id:
            self._save_project_ui_state(self._active_id)
            self._switch_project(project_id)

    def _switch_project(self, project_id: str) -> None:
        self._active_id = project_id
        self._settings.setValue("active_project", project_id)

        # Use cached library immediately if already loaded
        if project_id in self._libraries:
            self._activate_project(project_id)
            return

        # If a Lite download is already running for this project, restore the
        # progress UI rather than re-triggering a library load that will fail.
        launcher = self._launchers.get(project_id)
        if launcher and launcher.is_lite_downloading:
            self._lite_project_id = project_id
            self._show_lite_progress_ui(project_id)
            return

        cfg = get_project(project_id)
        display = cfg.display_name if cfg else project_id
        self._set_status(f"Loading {display}…")

        lib = self._make_library(project_id)
        if lib is None:
            QMessageBox.warning(
                self, "Project error",
                f"No root path configured for: {project_id}"
            )
            return

        self._loader = _LibraryLoaderThread(lib, project_id, parent=self)
        self._loader.loaded.connect(self._on_library_loaded)
        self._loader.load_error.connect(self._on_library_load_error)
        self._loader.loaded.connect(self._loader.deleteLater)
        self._loader.load_error.connect(self._loader.deleteLater)
        self._loader.start()

    def _import_media_pack(self) -> None:
        """Open the Import Media Pack dialog (Tools menu)."""
        collections = []
        for p in self._projects:
            pid  = p["id"]
            root = _from_stored_path(p.get("root", ""))
            cfg  = get_project(pid)
            if cfg and root and os.path.isdir(root):
                collections.append((cfg.display_name, pid, root))

        if not collections:
            QMessageBox.warning(
                self, "No collections configured",
                "Configure at least one collection root in Settings before importing a pack.",
            )
            return

        # Default to eXoDOS if present, otherwise whatever is first.
        default_id = next(
            (pid for _, pid, _ in collections if pid == "exodos"),
            collections[0][1],
        )
        dlg = MediaPackImportDialog(collections, default_id=default_id, parent=self)
        dlg.exec()

    def _redownload_lite(self) -> None:
        """Re-download Lite files for the active collection (Tools menu)."""
        if not self._active_id:
            QMessageBox.warning(self, "No collection", "No active collection is configured.")
            return
        self._start_lite_download(self._active_id)

    def _rebuild_index(self) -> None:
        """Copy torrent into collection and regenerate index.txt (Tools menu)."""
        if not self._active_id:
            QMessageBox.warning(self, "No collection", "No active collection is configured.")
            return
        torrent_path = self._torrent_path_for(self._active_id)
        if not torrent_path or not os.path.isfile(torrent_path):
            QMessageBox.warning(
                self, "No torrent configured",
                "No torrent file found for this collection.\n"
                "Open Settings and set the Torrent path.",
            )
            return
        entry = self._require_project_entry(self._active_id)
        if entry is None:
            return
        cfg, root = entry
        aria_dir = os.path.join(root, "eXo", "util", "aria")
        os.makedirs(aria_dir, exist_ok=True)
        torrent_fname = os.path.basename(torrent_path)
        dest_torrent = os.path.join(aria_dir, torrent_fname)
        if not (os.path.exists(dest_torrent) and os.path.samefile(torrent_path, dest_torrent)):
            shutil.copy2(torrent_path, dest_torrent)
        index_path = os.path.join(aria_dir, "index.txt")
        try:
            from core import aria_index as _ai
            count = _ai.build_index(dest_torrent, index_path)
            display = cfg.display_name if cfg else self._active_id
            QMessageBox.information(
                self, "Index rebuilt",
                f"Indexed {count:,} files for {display}.\n{index_path}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Index failed", str(exc))

    def _rerun_setup(self) -> None:
        """Re-extract Content archives for the active collection (Tools menu)."""
        cfg, root = self._project_entry(self._active_id)
        if not cfg or not root:
            QMessageBox.warning(self, "No collection", "No active collection is configured.")
            return
        ans = QMessageBox.question(
            self,
            f"Re-setup {cfg.display_name}?",
            f"Re-extract all Content archives for {cfg.display_name}?\n\n"
            "This overwrites existing images, catalogue, and launch scripts "
            "with the versions from the Content archives.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        launcher = self._launchers.get(self._active_id) or self._make_launcher(self._active_id)
        if not launcher:
            return
        if self._active_id not in self._launchers:
            self._connect_launcher(launcher)
            self._launchers[self._active_id] = launcher
        launcher.setup_collection()

    # ── menu build ────────────────────────────────────────────────────────────

    def _build_menu(self) -> None:
        mb = self.menuBar()
        assert mb is not None

        file_menu = mb.addMenu("File")
        assert file_menu is not None
        act_settings = QAction("Settings…", self)
        act_settings.setShortcut(QKeySequence.StandardKey.Preferences)
        act_settings.triggered.connect(self._open_settings)
        file_menu.addAction(act_settings)
        file_menu.addSeparator()
        act_quit = QAction("Quit", self)
        act_quit.setShortcut(QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(QApplication.quit)
        file_menu.addAction(act_quit)

        view_menu = mb.addMenu("View")
        assert view_menu is not None

        act_refresh = QAction("Refresh library", self)
        act_refresh.setShortcut(QKeySequence("F5"))
        act_refresh.triggered.connect(self._refresh_library)
        view_menu.addAction(act_refresh)

        view_menu.addSeparator()

        theme_menu = view_menu.addMenu("Theme")
        assert theme_menu is not None
        self._theme_actions: dict[str, QAction] = {}
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        for tname in themes.THEME_NAMES:
            act = QAction(tname, self)
            act.setCheckable(True)
            act.setChecked(tname == themes.current_name())
            act.triggered.connect(lambda _, n=tname: self._switch_theme(n))
            theme_group.addAction(act)
            theme_menu.addAction(act)
            self._theme_actions[tname] = act

        view_menu.addSeparator()

        act_reset_filters = QAction("Reset filters", self)
        act_reset_filters.setShortcut(QKeySequence("Ctrl+Shift+F"))
        act_reset_filters.triggered.connect(self._reset_filters)
        view_menu.addAction(act_reset_filters)

        act_reset_splitter = QAction("Reset split to 50/50", self)
        act_reset_splitter.triggered.connect(self._reset_splitter)
        view_menu.addAction(act_reset_splitter)

        act_reset_win = QAction("Reset window size and position", self)
        act_reset_win.triggered.connect(self._reset_window)
        view_menu.addAction(act_reset_win)

        tools_menu = mb.addMenu("Tools")
        assert tools_menu is not None
        self._act_setup = QAction("Re-setup Collection…", self)
        self._act_setup.setToolTip(
            "Extract Content archives for the active collection,\n"
            "updating images, game catalogue, and launch scripts."
        )
        self._act_setup.triggered.connect(self._rerun_setup)
        tools_menu.addAction(self._act_setup)

        self._act_lite_dl = QAction("Re-download Lite Files…", self)
        self._act_lite_dl.setToolTip(
            "Re-download the Lite metadata subset (images, XML database,\n"
            "launch scripts) for the active collection. Use this to restore\n"
            "missing Content zips or fetch updated Lite files."
        )
        self._act_lite_dl.triggered.connect(self._redownload_lite)
        tools_menu.addAction(self._act_lite_dl)

        self._act_rebuild_index = QAction("Rebuild Torrent Index…", self)
        self._act_rebuild_index.setToolTip(
            "Copy the configured torrent into the collection and regenerate\n"
            "index.txt so individual game ZIPs can be downloaded on demand."
        )
        self._act_rebuild_index.triggered.connect(self._rebuild_index)
        tools_menu.addAction(self._act_rebuild_index)

        tools_menu.addSeparator()
        act_import_pack = QAction("Import eXoDOS Media Pack…", self)
        act_import_pack.setToolTip(
            "Download and extract a supplemental torrent pack\n"
            "(e.g. the eXoDOS Media Pack with books, magazines,\n"
            "soundtracks, and videos) into an existing collection."
        )
        act_import_pack.triggered.connect(self._import_media_pack)
        tools_menu.addAction(act_import_pack)

        tools_menu.addSeparator()
        act_check_deps = QAction("Check Emulator Dependencies…", self)
        act_check_deps.setToolTip(
            "Check which emulator backends are installed and offer\n"
            "to install any missing ones via Homebrew."
        )
        act_check_deps.triggered.connect(self._open_emulator_deps)
        tools_menu.addAction(act_check_deps)

        help_menu = mb.addMenu("Help")
        assert help_menu is not None
        act_about = QAction("About", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

    def _build_status_bar(self) -> None:
        status = self.statusBar()
        assert status is not None
        self._status_label = QLabel("Ready")
        status.addWidget(self._status_label)
        self._build_scale_control(status)

    def _build_scale_control(self, status: QStatusBar) -> None:
        """Status-bar UI scale picker (persists choice; applies on restart)."""
        self._scale_combo = QComboBox()
        self._scale_combo.setToolTip(
            "Interface size for the current display.\n"
            f"Currently active: {ui_scale.applied_factor():.0%}.\n"
            "Changes apply after a restart."
        )
        self._scale_combo.addItem("Auto", userData=None)
        for f in ui_scale.STEP_FACTORS:
            self._scale_combo.addItem(f"{round(f * 100)}%", userData=f)

        setting = ui_scale.load_setting()
        if setting == ui_scale.AUTO:
            self._sync_auto_resolution()
        else:
            try:
                want = float(setting)
            except ValueError:
                want = None
            for i in range(self._scale_combo.count()):
                data = self._scale_combo.itemData(i)
                if data is not None and want is not None and abs(float(data) - want) < 0.01:
                    self._scale_combo.setCurrentIndex(i)
                    break

        status.addPermanentWidget(QLabel("UI scale"))
        status.addPermanentWidget(self._scale_combo)
        self._scale_combo.currentIndexChanged.connect(self._on_scale_selected)

    def _sync_auto_resolution(self) -> None:
        """Persist the factor Auto resolves to; main.py applies it next launch."""
        wh = self.windowHandle()
        scr = wh.screen() if wh is not None else None
        if scr is None:
            app = QApplication.instance()
            if isinstance(app, QApplication):  # instance() is typed as QCoreApplication
                scr = app.primaryScreen()
        if scr is None:
            return
        resolved = ui_scale.auto_tier(scr.availableGeometry().height())
        if ui_scale.stored_auto_factor() != resolved:
            ui_scale.save_auto_factor(resolved)

    def _on_scale_selected(self, _index: int) -> None:
        data = self._scale_combo.currentData()
        setting = ui_scale.AUTO if data is None else f"{float(data):g}"
        if setting == ui_scale.load_setting():
            return
        ui_scale.save_setting(setting)
        if data is None:
            self._sync_auto_resolution()
        target = ui_scale.stored_auto_factor() if data is None else float(data)
        label = self._scale_combo.currentText() if data is not None \
            else f"Auto ({target:.0%})"
        if abs(target - ui_scale.applied_factor()) < 0.01:
            self._set_status(f"UI scale {label} is already active.")
            return
        ans = QMessageBox.question(
            self, "Restart required",
            "Interface scaling takes effect at startup.\n\n"
            f"Restart {APP_NAME} now with {label} scaling?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            try:
                ui_scale.restart(target)
            except Exception as exc:
                # An escaping exception here would abort() the app (PyQt
                # escalates unhandled slot exceptions to qFatal).
                self._set_status(f"Restart failed ({exc}); scale applies on next launch.")
        else:
            self._set_status(f"UI scale {label} will apply on next launch.")

    # ── slots ─────────────────────────────────────────────────────────────────

    @pyqtSlot(object)
    def _on_game_selected(self, game: Game) -> None:
        self._detail_panel.show_game(game)
        self._detail_panel.set_favorite(
            self._favorites_store.is_favorite(self._active_id, game.id or "")
        )
        # Status bar intentionally untouched: it keeps the collection stats
        # ("N games · M installed"); the detail panel already shows the game.

    @pyqtSlot(str)
    def _on_favorite_toggled(self, game_id: str) -> None:
        self._favorites_store.toggle(self._active_id, game_id)
        self._settings.setValue("favorites", json.dumps(self._favorites_store.to_dict()))
        new_favs = self._favorites_store.get_set(self._active_id)
        list_panel = getattr(self, "_list_panel", None)
        if list_panel is not None:
            list_panel.set_favorites(new_favs)
        detail_panel = getattr(self, "_detail_panel", None)
        if detail_panel is not None:
            detail_panel.set_favorite(game_id in new_favs)

    @pyqtSlot(object)
    def _on_play_requested(self, game: Game) -> None:
        if not self._launcher:
            return
        self._detail_panel.stop_audio()   # release audio device before handing off to emulator

        # ── exception.bsh multi-engine / multi-conf variants ──────────────────
        launch_variants = getattr(game, "launch_variants", [])
        if len(launch_variants) > 1:
            dlg = LaunchVariantDialog(game.title, launch_variants, parent=self)
            if dlg.exec() != LaunchVariantDialog.DialogCode.Accepted:
                return
            chosen = launch_variants[dlg.selected_index]
            self._set_status(f"Launching {game.title}…")
            self._launcher.launch(game, launch_variant=chosen)
            return

        # ── eXoScummVM multi-platform variants (directory choice) ─────────────
        cfg, root = self._project_entry(self._active_id)
        if cfg and root:
            scummvm_dirs = cfg.scummvm_variants(root, game)
            if len(scummvm_dirs) > 1:
                platform_variants = [
                    LaunchVariant(label=d, engine="scummvm", scummvm_path=d)
                    for d in scummvm_dirs
                ]
                dlg = LaunchVariantDialog(game.title, platform_variants, parent=self)
                if dlg.exec() != LaunchVariantDialog.DialogCode.Accepted:
                    return
                variant = scummvm_dirs[dlg.selected_index]
                self._set_status(f"Launching {game.title}…")
                self._launcher.launch(game, variant=variant)
                return

        # ── eXoDREAMM multi-variant games (Floppy / CD / language pick) ──────
        if cfg and root:
            dreamm_dirs = cfg.dreamm_variants(root, game)
            if len(dreamm_dirs) > 1:
                variant_options = [
                    LaunchVariant(label=d, engine="dreamm") for d in dreamm_dirs
                ]
                dlg = LaunchVariantDialog(game.title, variant_options, parent=self)
                if dlg.exec() != LaunchVariantDialog.DialogCode.Accepted:
                    return
                variant = dreamm_dirs[dlg.selected_index]
                self._set_status(f"Launching {game.title}…")
                self._launcher.launch(game, variant=variant)
                return

        self._set_status(f"Launching {game.title}…")
        self._launcher.launch(game)

    @pyqtSlot(object)
    def _on_install_requested(self, game: Game) -> None:
        if self._launcher:
            if not getattr(game, "zip_present", True):
                # Lite mode — ZIP must be acquired first
                self._set_status(f"Fetching {game.title}…")
                self._launcher.fetch(game)
            else:
                self._set_status(f"Installing {game.title}…")
                self._launcher.install(game)

    @pyqtSlot(object)
    def _on_uninstall_requested(self, game: Game) -> None:
        reply = QMessageBox.question(
            self, "Uninstall game",
            f"Remove installed files for '{game.title}'?\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes and self._launcher:
            self._set_status(f"Uninstalling {game.title}…")
            self._launcher.uninstall(game)

    @pyqtSlot()
    def _on_cancel_requested(self) -> None:
        if self._launcher:
            self._launcher.cancel_fetch()
            self._set_status("Cancelling download…")

    @pyqtSlot(str)
    def _on_launch_started(self, game_id: str) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        if game:
            self._set_status(f"Running: {game.title}")

    @pyqtSlot(str, int)
    def _on_launch_finished(self, game_id: str, rc: int) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        name = game.title if game else game_id
        self._set_status(f"{name} exited (code {rc})")

    @pyqtSlot(str, str)
    def _on_launch_error(self, game_id: str, msg: str) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        name = game.title if game else game_id
        QMessageBox.warning(self, "Launch error", f"Could not launch {name}:\n{msg}")
        self._set_status(f"Launch failed: {name}")

    @pyqtSlot(str, int, int)
    def _on_install_progress(self, _game_id: str, current: int, total: int) -> None:
        self._detail_panel.set_installing(current, total)

    @pyqtSlot(str, bool, str)
    def _on_install_finished(self, game_id: str, success: bool, msg: str) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        if game:
            game.installed = success
        if success and game and lib:
            lib.refresh_game_extras(game)
            self._detail_panel.show_game(game)
        else:
            self._detail_panel.set_install_done(success, msg)
        if hasattr(self, "_list_panel"):
            self._list_panel.refresh()
        if success:
            name = game.title if game else game_id
            self._set_status(f"Installed: {name}")
        else:
            QMessageBox.warning(self, "Install error", msg)

    @pyqtSlot(str, bool, str)
    def _on_uninstall_finished(self, game_id: str, success: bool, msg: str) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        if game and success:
            game.installed = False
        self._detail_panel.set_uninstall_done(success, msg)
        if hasattr(self, "_list_panel"):
            self._list_panel.refresh()
        if success:
            name = game.title if game else game_id
            self._set_status(f"Uninstalled: {name}")
        else:
            QMessageBox.warning(self, "Uninstall error", msg)

    @pyqtSlot(str, str)
    def _on_fetch_phase(self, _game_id: str, phase: str) -> None:
        self._detail_panel.set_fetch_phase(phase)
        self._set_status(phase)

    @pyqtSlot(str, int, int)
    def _on_fetch_progress(self, _game_id: str, current: int, total: int) -> None:
        self._detail_panel.set_installing(current, total)

    @pyqtSlot(str, bool, str)
    def _on_fetch_finished(self, game_id: str, success: bool, msg: str) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        if game and success:
            game.installed = True
            game.zip_present = True
        if success and game and lib:
            lib.refresh_game_extras(game)
            self._detail_panel.show_game(game)
        else:
            self._detail_panel.set_install_done(success, msg)
        if hasattr(self, "_list_panel"):
            self._list_panel.refresh()
        if success:
            name = game.title if game else game_id
            self._set_status(f"Installed: {name}")
        else:
            QMessageBox.warning(self, "Download error", msg)

    @pyqtSlot(str)
    def _on_fetch_cancelled(self, game_id: str) -> None:
        lib = self._library
        game = lib.get_by_id(game_id) if lib else None
        name = game.title if game else game_id
        self._detail_panel.set_fetch_cancelled()
        self._set_status(f"Download cancelled: {name}")

    @pyqtSlot(str)
    def _on_lite_phase(self, phase: str) -> None:
        if hasattr(self, "_lite_phase_label"):
            self._lite_phase_label.setText(phase)
        self._set_status(phase)

    @pyqtSlot(int, int)
    def _on_lite_progress(self, current: int, total: int) -> None:
        if hasattr(self, "_lite_bar"):
            if total > 0:
                self._lite_bar.setRange(0, total)
                self._lite_bar.setValue(current)
            else:
                self._lite_bar.setRange(0, 0)

    @pyqtSlot(bool, str)
    def _on_lite_finished(self, success: bool, msg: str) -> None:
        project_id = getattr(self, "_lite_project_id", self._active_id)
        if success:
            self._set_status(f"{msg} Loading library…")
            self._active_id = project_id
            self._loading = LoadingWidget(self)
            self._set_content_page(self._loading)
            QTimer.singleShot(100, self._load_active_project)
        else:
            QMessageBox.critical(self, "Lite download failed", msg)
            self._show_no_library_ui(project_id, msg)

    @pyqtSlot()
    def _on_lite_cancelled(self) -> None:
        project_id = getattr(self, "_lite_project_id", self._active_id)
        self._set_status("Lite download cancelled.")
        self._show_no_library_ui(project_id)

    # ── menu actions ──────────────────────────────────────────────────────────

    def _switch_theme(self, name: str) -> None:
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        themes.set_theme(name, app)
        self._settings.setValue("theme", name)
        for tname, act in self._theme_actions.items():
            act.setChecked(tname == name)
        if hasattr(self, "_list_panel"):
            self._list_panel.apply_theme()
        if hasattr(self, "_detail_panel"):
            self._detail_panel.rebuild_ui()

    def _reset_filters(self) -> None:
        if hasattr(self, "_list_panel"):
            self._list_panel.reset_filters()

    def _reset_splitter(self) -> None:
        if hasattr(self, "_splitter"):
            w = self._splitter.width() or WINDOW_W
            self._splitter.setSizes([w // 2, w // 2])
            self._settings.remove("window/splitter")

    def _reset_window(self) -> None:
        self._settings.remove("window/geometry")
        self._settings.remove("window/splitter")
        self.resize(WINDOW_W, WINDOW_H)
        screen = QApplication.primaryScreen()
        if screen:
            sg = screen.availableGeometry()
            self.move(sg.center() - self.rect().center())
        if hasattr(self, "_splitter"):
            w = self._splitter.width() or WINDOW_W
            self._splitter.setSizes([w // 2, w // 2])

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._settings, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._on_settings_changed()

    def _on_settings_changed(self) -> None:
        """Reload projects list and refresh the active project."""
        self._libraries.clear()
        self._launchers.clear()

        raw = self._settings.value("projects", "[]")
        try:
            self._projects = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            self._projects = []

        if not any(p["id"] == self._active_id for p in self._projects):
            self._active_id = self._projects[0]["id"] if self._projects else ""

        if self._projects:
            # Drop all panel references. _splitter may be orphaned (setParent(None)
            # inside _set_content_page), in which case setCentralWidget won't delete
            # it — explicit deleteLater ensures it's cleaned up regardless.
            for _attr in ("_list_panel", "_detail_panel", "_splitter",
                          "_page_container", "_project_tabs"):
                if hasattr(self, _attr):
                    widget_ref = getattr(self, _attr)
                    widget_ref.deleteLater()
                    delattr(self, _attr)
            self._loading = LoadingWidget(self)
            self.setCentralWidget(self._loading)
            QTimer.singleShot(100, self._load_active_project)
        else:
            self._show_no_project_ui()

    def _refresh_library(self) -> None:
        if not self._active_id:
            return
        lib = self._make_library(self._active_id)
        if lib is None:
            return
        self._set_status("Refreshing…")
        project_id = self._active_id

        def _on_refresh_done(refreshed_lib, pid: str) -> None:
            if pid != self._active_id:
                return
            self._libraries[pid] = refreshed_lib
            if hasattr(self, "_list_panel"):
                self._list_panel.set_library(refreshed_lib)
            self._set_status(f"Refreshed: {len(refreshed_lib.games):,} games")

        self._refresh_loader = _LibraryLoaderThread(lib, project_id, force_reload=True, parent=self)
        self._refresh_loader.loaded.connect(_on_refresh_done)
        self._refresh_loader.loaded.connect(self._refresh_loader.deleteLater)
        self._refresh_loader.load_error.connect(self._refresh_loader.deleteLater)
        self._refresh_loader.start()

    def _open_emulator_deps(self) -> None:
        from gui.emulator_check_dialog import EmulatorCheckDialog
        dlg = EmulatorCheckDialog(self)
        dlg.exec()

    def _show_about(self) -> None:
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<b>{APP_NAME} (Qt)</b><br>"
            f"v{APP_VERSION} (alpha)<br><br>"
            "A Python/PyQt6 GUI launcher for eXo retro-game collections.<br>"
            "Supports all eXo projects independently — no merging required.<br>"
            "Runs on macOS and Linux.<br><br>"
            "Based on the eXo projects by The eXo Team (retro-exo.com)."
        )

    # ── window lifecycle ──────────────────────────────────────────────────────

    def stop_background_loads(self) -> None:
        """Abort and reap any in-flight library loader threads.

        Destroying a QThread while it runs makes Qt qFatal -> abort(), so every
        quit path must run this before teardown.  GameLibrary.load() polls
        isInterruptionRequested between stages, so the wait lasts at most one
        stage, not the whole load.  findChildren() (rather than the attributes)
        skips loader threads already deleted via deleteLater.
        """
        for thread in self.findChildren(_LibraryLoaderThread):
            thread.requestInterruption()
            thread.wait()

    def closeEvent(self, a0) -> None:  # noqa: N802
        self.stop_background_loads()
        self._save_project_ui_state(self._active_id)
        self._settings.setValue("window/geometry", self.saveGeometry())
        if hasattr(self, "_splitter"):
            self._settings.setValue("window/splitter", self._splitter.saveState())
        super().closeEvent(a0)

    def _set_status(self, text: str) -> None:
        self._status_label.setText(text)
