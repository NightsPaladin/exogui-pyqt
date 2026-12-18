"""Projects, settings, and emulator configuration UI components."""

import json
import os
import shutil
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.emulator_deps import EmulatorSpec

from PyQt6.QtCore import QSettings, Qt, pyqtSlot
from PyQt6.QtGui import QColor, QPalette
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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.project import ALL_PROJECTS, get_project
from gui import themes
from gui.pin_dialog import (
    PinEntryDialog,
    PinSetupDialog,
    clear_pin,
    has_pin,
    is_session_unlocked,
    set_pin,
    unlock_session,
)

# Constants shared with window.py
_APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_HINT_TEXT_STYLE = "color: gray; font-size: 11px;"
_STATUS_DOT_STYLES = {
    "missing": "color: gray;",
    "ok": "color: green;",
    "error": "color: red;",
}


def _read_bool_setting(settings: QSettings, key: str, default: bool = False) -> bool:
    """Read a QSettings boolean while tolerating older string-backed values."""
    value = settings.value(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return default if value is None else bool(value)


def _to_stored_path(path: str) -> str:
    """Convert an absolute path to a stored (relative-to-_APP_DIR) path.

    Relative paths and empty strings pass through unchanged.
    Storing relative paths makes the QSettings portable across drive remounts.
    """
    if not path:
        return path
    try:
        return os.path.relpath(path, _APP_DIR)
    except ValueError:
        # os.path.relpath raises on Windows when paths span different drives;
        # fall back to storing the absolute path in that case.
        return path


def _from_stored_path(path: str) -> str:
    """Resolve a stored path (possibly relative) to an absolute path.

    Absolute paths pass through unchanged (backward-compat with older settings).
    Empty strings pass through unchanged.
    """
    if not path:
        return path
    return os.path.abspath(os.path.join(_APP_DIR, path))


# ── per-project row widget ────────────────────────────────────────────────────

class _ProjectRow(QWidget):
    """One row in the Settings > Projects section."""

    def __init__(self, project_id: str, root: str,
                 zip_source_path: str = "", torrent_path: str = "",
                 show_mature: bool = False,
                 settings: QSettings | None = None,
                 parent=None,
                 zebra: bool = False):
        super().__init__(parent)
        self.project_id = project_id
        self._settings = settings

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        def _sub_label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setFixedWidth(96)
            lbl.setStyleSheet(_HINT_TEXT_STYLE)
            return lbl

        def _spacer() -> QWidget:
            sp = QWidget()
            sp.setFixedWidth(28)
            return sp

        # ── Row 1: project name + root path ──────────────────────────────────
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        cfg = get_project(project_id)
        name_label = QLabel(cfg.display_name if cfg else project_id)
        name_label.setFixedWidth(96)
        name_label.setStyleSheet("font-weight:bold;")

        self._root_edit = QLineEdit(root)
        self._root_edit.setPlaceholderText("Path to project root…")

        browse_btn = QPushButton("Browse…")
        browse_btn.setFixedWidth(80)
        browse_btn.clicked.connect(self._browse_root)

        self._remove_btn = QPushButton("✕")
        self._remove_btn.setFixedWidth(28)
        self._remove_btn.setToolTip("Remove this project")

        row1.addWidget(name_label)
        row1.addWidget(self._root_edit, 1)
        row1.addWidget(browse_btn)
        row1.addWidget(self._remove_btn)

        # ── Row 2: optional game source path ─────────────────────────────────
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        self._zip_source_edit = QLineEdit(zip_source_path)
        self._zip_source_edit.setPlaceholderText(
            "Optional: collection root or game ZIP folder (local drive or NAS)…"
        )
        self._zip_source_edit.setToolTip(
            "Lite mode only. Point this to an eXo collection root directory\n"
            "(e.g. /Volumes/BigDrive/eXoDOS) or directly to a folder of game ZIPs.\n"
            "When a collection root is given, both game ZIPs and GameData extras\n"
            "are sourced from it. The GUI copies from here before trying the torrent."
        )

        browse_zip_btn = QPushButton("Browse…")
        browse_zip_btn.setFixedWidth(80)
        browse_zip_btn.clicked.connect(self._browse_zip_source)

        row2.addWidget(_sub_label("Game Source"))
        row2.addWidget(self._zip_source_edit, 1)
        row2.addWidget(browse_zip_btn)
        row2.addWidget(_spacer())

        # ── Row 3: optional torrent file path ────────────────────────────────
        row3 = QHBoxLayout()
        row3.setSpacing(8)

        self._torrent_edit = QLineEdit(torrent_path)
        self._torrent_edit.setPlaceholderText(
            "Optional: path to .torrent file for Lite download…"
        )
        self._torrent_edit.setToolTip(
            "Point to the project's .torrent file (e.g. eXoDOS.torrent).\n"
            "Used by the Lite download to fetch only the metadata subset\n"
            "(images, XML database, launch scripts) without the game ZIPs."
        )

        browse_torrent_btn = QPushButton("Browse…")
        browse_torrent_btn.setFixedWidth(80)
        browse_torrent_btn.clicked.connect(self._browse_torrent)

        row3.addWidget(_sub_label("Torrent"))
        row3.addWidget(self._torrent_edit, 1)
        row3.addWidget(browse_torrent_btn)
        row3.addWidget(_spacer())

        # ── Row 4: mature-content override (intentionally low-profile) ─────────
        row4 = QHBoxLayout()
        row4.setSpacing(8)
        self._mature_cb = QCheckBox("Include adult/mature titles")
        self._mature_cb.setChecked(show_mature)
        self._mature_cb.setStyleSheet(_HINT_TEXT_STYLE)
        self._mature_cb.setToolTip(
            "When unchecked (default), only family-friendly titles are shown\n"
            "if this collection provides a family-friendly game list.\n"
            "Check to show all titles including adult/mature content."
        )
        row4.addWidget(_sub_label(""))          # indent to align with other rows
        row4.addWidget(self._mature_cb)
        row4.addStretch()

        self._mature_cb.clicked.connect(self._on_mature_clicked)

        layout.addLayout(row1)
        layout.addLayout(row2)
        layout.addLayout(row3)
        layout.addLayout(row4)

        if zebra:
            pal = self.palette()
            pal.setColor(QPalette.ColorRole.Window, QColor(themes.current().bg_card))
            self.setPalette(pal)
            self.setAutoFillBackground(True)

    def _on_mature_clicked(self, checked: bool) -> None:
        if not checked:
            return  # disabling is always allowed
        if is_session_unlocked():
            return  # already verified PIN this session
        if not self._settings or not has_pin(self._settings):
            return  # no PIN set — no restriction
        # Revert the visual tick until PIN is verified
        self._mature_cb.blockSignals(True)
        self._mature_cb.setChecked(False)
        self._mature_cb.blockSignals(False)
        dlg = PinEntryDialog(self._settings, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            unlock_session()
            self._mature_cb.blockSignals(True)
            self._mature_cb.setChecked(True)
            self._mature_cb.blockSignals(False)

    def _browse_root(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select project root", self._root_edit.text())
        if d:
            self._root_edit.setText(d)

    def _browse_zip_source(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, "Select game source folder", self._zip_source_edit.text()
        )
        if d:
            self._zip_source_edit.setText(d)

    def _browse_torrent(self) -> None:
        current = self._torrent_edit.text().strip()
        start = os.path.dirname(current) if current else os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self, "Select torrent file", start, "Torrent files (*.torrent)"
        )
        if path:
            self._torrent_edit.setText(path)

    @property
    def root(self) -> str:
        return self._root_edit.text().strip()

    @property
    def show_mature(self) -> bool:
        return self._mature_cb.isChecked()

    @property
    def zip_source_path(self) -> str:
        return self._zip_source_edit.text().strip()

    @property
    def torrent_path(self) -> str:
        return self._torrent_edit.text().strip()

    @property
    def remove_button(self) -> QPushButton:
        return self._remove_btn


# ── emulator helpers ─────────────────────────────────────────────────────────

def _brew_path() -> str:
    """Return PATH with Homebrew prefixes prepended (macOS only)."""
    parts = list(os.environ.get("PATH", "").split(os.pathsep))
    if sys.platform == "darwin":
        for prefix in ("/opt/homebrew", "/usr/local"):
            for sub in ("bin", "sbin"):
                p = f"{prefix}/{sub}"
                if os.path.isdir(p) and p not in parts:
                    parts.insert(0, p)
    return os.pathsep.join(parts)


def _resolve_app_bundle(path: str) -> str:
    """Resolve a macOS .app bundle to its inner executable.

    Reads Contents/Info.plist → CFBundleExecutable; falls back to the first
    executable found in Contents/MacOS/.  Non-.app paths pass through unchanged,
    so bare commands (e.g. 'dosbox-staging') are returned as-is.
    """
    if not path or not path.endswith(".app") or not os.path.isdir(path):
        return path
    try:
        import plistlib
        plist = os.path.join(path, "Contents", "Info.plist")
        if os.path.isfile(plist):
            with open(plist, "rb") as f:
                info = plistlib.load(f)
            exe_name = info.get("CFBundleExecutable", "")
            if exe_name:
                exe_path = os.path.join(path, "Contents", "MacOS", exe_name)
                if os.path.isfile(exe_path):
                    return exe_path
    except Exception:
        pass
    # Fallback: first executable found in Contents/MacOS/
    macos_dir = os.path.join(path, "Contents", "MacOS")
    if os.path.isdir(macos_dir):
        candidates = sorted(
            p for p in (os.path.join(macos_dir, n) for n in os.listdir(macos_dir))
            if os.path.isfile(p) and os.access(p, os.X_OK)
        )
        if candidates:
            return candidates[0]
    return path


def _load_emulators_from_settings(settings: QSettings) -> dict[str, str]:
    """Return {family_name: resolved_command} from settings (macOS only).

    .app bundle paths are resolved to their inner executable so the launcher
    receives a plain executable path.  Bare commands pass through unchanged.
    On Linux dosbox_linux.txt already contains full commands, so no overrides
    are needed and an empty dict is returned.
    """
    if sys.platform.startswith("linux"):
        return {}
    raw = settings.value("emulators", None)
    if raw is None:
        # Migrate from legacy individual keys if present
        old = {
            "dosbox-staging": settings.value("dosbox_staging", ""),
            "dosbox-x":       settings.value("dosbox_x", ""),
            "dosbox-ece":     settings.value("dosbox_ece", ""),
            "scummvm":        settings.value("scummvm", ""),
        }
        entries = [{"name": k, "command": v} for k, v in old.items() if v]
        if not entries:
            return {}
    else:
        try:
            entries = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            entries = []
    return {
        e["name"]: _resolve_app_bundle(e.get("command", ""))
        for e in entries if e.get("name")
    }


# ── per-emulator config row (structured, fixed name) ─────────────────────────

class _EmulatorConfigRow(QWidget):
    """
    One row in the Settings > Emulators section.

    Displays a fixed emulator name and key, an editable command/path field,
    a Browse button (for .app bundles), and a live status dot.
    """

    def __init__(self, spec: "EmulatorSpec", command: str = "", parent=None, zebra: bool = False):
        super().__init__(parent)
        self._spec = spec

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 3)
        layout.setSpacing(8)

        # Fixed name block
        name_w = QWidget()
        name_w.setFixedWidth(148)
        name_layout = QVBoxLayout(name_w)
        name_layout.setContentsMargins(0, 0, 0, 0)
        name_layout.setSpacing(0)
        disp = QLabel(f"<b>{spec.display_name}</b>")
        name_layout.addWidget(disp)

        # Command / path field
        hint = (spec.check_commands[0] if spec.check_commands else spec.name)
        self._cmd = QLineEdit(command)
        self._cmd.setPlaceholderText(f".app bundle or bare command  (e.g. {hint})")
        self._cmd.setToolTip(
            "Path to a .app bundle (e.g. /Applications/DOSBox-Staging.app)\n"
            "or a bare command name if the emulator is on your PATH\n"
            "(e.g. dosbox-staging installed via Homebrew)."
        )
        self._cmd.textChanged.connect(self._refresh_status)

        # Browse button — opens dir picker so .app bundles can be selected
        browse = QPushButton("Browse…")
        browse.setFixedWidth(80)
        browse.clicked.connect(self._browse)

        # Status dot
        self._dot = QLabel("●")
        self._dot.setFixedWidth(20)
        self._dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._refresh_status()

        layout.addWidget(name_w)
        layout.addWidget(self._cmd, 1)
        layout.addWidget(browse)
        layout.addWidget(self._dot)

        if zebra:
            pal = self.palette()
            pal.setColor(QPalette.ColorRole.Window, QColor(themes.current().bg_card))
            self.setPalette(pal)
            self.setAutoFillBackground(True)

    def _refresh_status(self) -> None:
        cmd = self._cmd.text().strip()
        if not cmd:
            self._dot.setStyleSheet(_STATUS_DOT_STYLES["missing"])
            self._dot.setToolTip("Not configured")
            return
        if os.path.exists(cmd):
            self._dot.setStyleSheet(_STATUS_DOT_STYLES["ok"])
            self._dot.setToolTip("Found")
            return

        which_result = shutil.which(cmd, path=_brew_path())
        if which_result:
            self._dot.setStyleSheet(_STATUS_DOT_STYLES["ok"])
            self._dot.setToolTip(f"Found on PATH: {which_result}")
            return

        self._dot.setStyleSheet(_STATUS_DOT_STYLES["error"])
        self._dot.setToolTip("Not found — check the path or install the emulator")

    def _browse(self) -> None:
        current = self._cmd.text().strip()
        start = (
            os.path.dirname(current) if current and os.path.exists(current)
            else "/Applications" if sys.platform == "darwin"
            else os.path.expanduser("~")
        )
        path = QFileDialog.getExistingDirectory(
            self, f"Select {self._spec.display_name}",
            start,
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontUseNativeDialog,
        )
        if path:
            self._cmd.setText(path)

    @property
    def name(self) -> str:
        return self._spec.name

    @property
    def command(self) -> str:
        return self._cmd.text().strip()


# ── add-project dialog ────────────────────────────────────────────────────────

class _AddProjectDialog(QDialog):
    """Pick a known eXo project, choose where to install it, and optionally
    configure the torrent and ZIP-source paths up front."""

    def __init__(self, existing_ids: list[str], default_parent: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add eXo Project")
        self.setMinimumWidth(540)

        self._available = [p for p in ALL_PROJECTS if p.id not in existing_ids]

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # ── Main form ─────────────────────────────────────────────────────────
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setSpacing(8)

        self._combo = QComboBox()
        for p in self._available:
            self._combo.addItem(p.display_name, p.id)
        form.addRow("Project:", self._combo)

        parent_w = QWidget()
        parent_row = QHBoxLayout(parent_w)
        parent_row.setContentsMargins(0, 0, 0, 0)
        parent_row.setSpacing(6)
        self._parent_edit = QLineEdit(default_parent)
        self._parent_edit.setPlaceholderText("Directory to install into…")
        browse_parent = QPushButton("Browse…")
        browse_parent.setFixedWidth(80)
        browse_parent.clicked.connect(self._browse_parent)
        parent_row.addWidget(self._parent_edit, 1)
        parent_row.addWidget(browse_parent)
        form.addRow("Install in:", parent_w)

        self._folder_edit = QLineEdit()
        self._folder_edit.setToolTip(
            "Folder name that will be created inside the install location.\n"
            "Pre-filled from the project's torrent name — edit if you need."
        )
        form.addRow("Folder name:", self._folder_edit)

        self._path_label = QLabel()
        self._path_label.setStyleSheet(_HINT_TEXT_STYLE)
        self._path_label.setWordWrap(True)
        form.addRow("Full path:", self._path_label)

        layout.addLayout(form)

        # ── Optional section ──────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(sep)

        opt_label = QLabel("Optional — can be configured later in Settings:")
        opt_label.setStyleSheet(_HINT_TEXT_STYLE)
        layout.addWidget(opt_label)

        opt_form = QFormLayout()
        opt_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        opt_form.setSpacing(8)

        torrent_w = QWidget()
        torrent_row = QHBoxLayout(torrent_w)
        torrent_row.setContentsMargins(0, 0, 0, 0)
        torrent_row.setSpacing(6)
        self._torrent_edit = QLineEdit()
        self._torrent_edit.setPlaceholderText("Path to .torrent file…")
        browse_torrent = QPushButton("Browse…")
        browse_torrent.setFixedWidth(80)
        browse_torrent.clicked.connect(self._browse_torrent)
        torrent_row.addWidget(self._torrent_edit, 1)
        torrent_row.addWidget(browse_torrent)
        opt_form.addRow("Torrent:", torrent_w)

        zip_w = QWidget()
        zip_row = QHBoxLayout(zip_w)
        zip_row.setContentsMargins(0, 0, 0, 0)
        zip_row.setSpacing(6)
        self._zip_edit = QLineEdit()
        self._zip_edit.setPlaceholderText("Collection root or game ZIP folder (Lite mode)…")
        self._zip_edit.setToolTip(
            "Point to an eXo collection root (e.g. /Volumes/BigDrive/eXoDOS)\n"
            "or directly to a folder of game ZIPs.\n"
            "A collection root also sources GameData extras automatically."
        )
        browse_zip = QPushButton("Browse…")
        browse_zip.setFixedWidth(80)
        browse_zip.clicked.connect(self._browse_zip)
        zip_row.addWidget(self._zip_edit, 1)
        zip_row.addWidget(browse_zip)
        opt_form.addRow("Game source:", zip_w)

        layout.addLayout(opt_form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Wire live updates
        self._combo.currentIndexChanged.connect(self._on_project_changed)
        self._parent_edit.textChanged.connect(self._update_path)
        self._folder_edit.textChanged.connect(self._update_path)

        self._on_project_changed(0)

    # ── internal ──────────────────────────────────────────────────────────────

    def _on_project_changed(self, idx: int) -> None:
        if 0 <= idx < len(self._available):
            cfg = self._available[idx]
            folder = cfg.torrent_name.removesuffix(".torrent") or cfg.display_name
            self._folder_edit.setText(folder)
        self._update_path()

    def _update_path(self) -> None:
        parent = self._parent_edit.text().strip()
        folder = self._folder_edit.text().strip()
        self._path_label.setText(os.path.join(parent, folder) if parent and folder
                                 else parent or folder)

    def _browse_parent(self) -> None:
        current = self._parent_edit.text().strip()
        start = current if current and os.path.isdir(current) else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "Select install location", start)
        if d:
            self._parent_edit.setText(d)

    def _browse_torrent(self) -> None:
        current = self._torrent_edit.text().strip()
        start = os.path.dirname(current) if current else os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self, "Select torrent file", start, "Torrent files (*.torrent)"
        )
        if path:
            self._torrent_edit.setText(path)

    def _browse_zip(self) -> None:
        current = self._zip_edit.text().strip()
        start = current if current and os.path.isdir(current) else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "Select game source folder", start)
        if d:
            self._zip_edit.setText(d)

    def _on_accept(self) -> None:
        parent = self._parent_edit.text().strip()
        folder = self._folder_edit.text().strip()
        if not parent or not folder:
            QMessageBox.warning(
                self, "Missing path",
                "Please specify both an install location and a folder name."
            )
            return
        full = os.path.join(parent, folder)
        try:
            os.makedirs(full, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(
                self, "Cannot create directory",
                f"Could not create:\n{full}\n\n{exc}"
            )
            return
        self.accept()

    # ── properties ────────────────────────────────────────────────────────────

    @property
    def selected_project_id(self) -> str:
        idx = self._combo.currentIndex()
        return self._available[idx].id if 0 <= idx < len(self._available) else ""

    @property
    def root_path(self) -> str:
        return os.path.join(self._parent_edit.text().strip(), self._folder_edit.text().strip())

    @property
    def torrent_path(self) -> str:
        return self._torrent_edit.text().strip()

    @property
    def zip_source_path(self) -> str:
        return self._zip_edit.text().strip()


# ── settings dialog ───────────────────────────────────────────────────────────

class SettingsDialog(QDialog):
    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(640)
        self.setMinimumHeight(480)
        self._settings = settings
        self._project_rows: list[_ProjectRow] = []
        self._emu_config_rows: list[_EmulatorConfigRow] = []

        outer = QVBoxLayout(self)
        outer.setSpacing(10)

        tabs = QTabWidget()

        # ── Tab: Projects ─────────────────────────────────────────────────────
        projects_page = QWidget()
        projects_layout = QVBoxLayout(projects_page)
        projects_layout.setContentsMargins(8, 8, 8, 8)

        # Column headers
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        hdr_name = QLabel("Project")
        hdr_name.setFixedWidth(96)
        hdr_name.setStyleSheet("font-weight:bold; color:gray; font-size:11px;")
        hdr_path = QLabel("Root Path  /  ZIP Source (Lite mode)")
        hdr_path.setStyleSheet("font-weight:bold; color:gray; font-size:11px;")
        hdr.addWidget(hdr_name)
        hdr.addWidget(hdr_path, 1)
        hdr.addWidget(QLabel(""), 0)       # placeholder for Browse button
        hdr.addWidget(QLabel(""))          # placeholder for Remove button
        projects_layout.addLayout(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        projects_layout.addWidget(sep)

        # Scrollable rows area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._rows_widget = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_widget)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(2)
        self._rows_layout.addStretch()
        scroll.setWidget(self._rows_widget)
        projects_layout.addWidget(scroll, 1)

        # Load existing projects — resolve stored (possibly relative) paths to absolute
        raw = settings.value("projects", "[]")
        try:
            projects = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            projects = []
        for p in projects:
            zsp = settings.value(f"project_{p['id']}/zip_source_path", "")
            tp  = settings.value(f"project_{p['id']}/torrent_path", "")
            mature = _read_bool_setting(settings, f"project_{p['id']}/show_mature")
            self._add_row(
                p["id"],
                _from_stored_path(p.get("root", "")),
                _from_stored_path(zsp),
                _from_stored_path(tp),
                show_mature=mature,
            )

        add_btn = QPushButton("＋  Add Project…")
        add_btn.setFixedWidth(160)
        add_btn.clicked.connect(self._add_project)
        projects_layout.addWidget(add_btn, 0, Qt.AlignmentFlag.AlignLeft)

        tabs.addTab(projects_page, "Projects")

        # ── Tab: Emulators (macOS only) ────────────────────────────────────────
        # On Linux, dosbox_linux.txt already contains full flatpak commands so
        # no overrides are needed and this tab is omitted.
        if sys.platform == "darwin":
            from core.emulator_deps import EMULATOR_GROUPS

            emu_page = QWidget()
            emu_layout = QVBoxLayout(emu_page)
            emu_layout.setContentsMargins(8, 8, 8, 8)

            # Top bar: note + "Get Emulators" link
            top_bar = QHBoxLayout()
            top_note = QLabel(
                "<span style='color:gray;font-size:11px;'>"
                "Point each emulator to its .app bundle or bare command name. "
                "● = found  ● = not found</span>"
            )
            top_note.setWordWrap(True)
            get_btn = QPushButton("Get Emulators…")
            get_btn.setToolTip("Show download links for all emulator backends")
            get_btn.setFixedWidth(130)
            get_btn.clicked.connect(self._open_get_emulators)
            top_bar.addWidget(top_note, 1)
            top_bar.addWidget(get_btn)
            emu_layout.addLayout(top_bar)

            emu_sep = QFrame()
            emu_sep.setFrameShape(QFrame.Shape.HLine)
            emu_layout.addWidget(emu_sep)

            emu_scroll = QScrollArea()
            emu_scroll.setWidgetResizable(True)
            emu_scroll.setFrameShape(QFrame.Shape.NoFrame)

            emu_content = QWidget()
            emu_content_layout = QVBoxLayout(emu_content)
            emu_content_layout.setContentsMargins(4, 4, 4, 4)
            emu_content_layout.setSpacing(6)

            # Build saved-command lookup from settings
            saved: dict[str, str] = {}
            raw_emu = settings.value("emulators", None)
            if raw_emu is None:
                # Migrate from legacy individual keys
                for old_name, old_key in [
                    ("dosbox-staging", "dosbox_staging"),
                    ("dosbox-x",       "dosbox_x"),
                    ("dosbox-ece",     "dosbox_ece"),
                    ("scummvm",        "scummvm"),
                ]:
                    v = settings.value(old_key, "")
                    if v:
                        saved[old_name] = v
            else:
                try:
                    for e in json.loads(raw_emu):
                        if e.get("name"):
                            saved[e["name"]] = e.get("command", "")
                except (json.JSONDecodeError, TypeError):
                    pass

            # Render grouped rows
            for group in EMULATOR_GROUPS:
                specs = group.specs()
                if not specs:
                    continue
                grp_lbl = QLabel(group.label)
                grp_lbl.setStyleSheet(
                    f"color: {themes.current().text_med}; font-weight: bold; font-size: 12px;"
                )
                emu_content_layout.addWidget(grp_lbl)
                for i, spec in enumerate(specs):
                    row = _EmulatorConfigRow(spec, saved.get(spec.name, ""),
                                             zebra=i % 2 == 1)
                    emu_content_layout.addWidget(row)
                    self._emu_config_rows.append(row)
                grp_div = QFrame()
                grp_div.setFrameShape(QFrame.Shape.HLine)
                emu_content_layout.addWidget(grp_div)

            emu_content_layout.addStretch()
            emu_scroll.setWidget(emu_content)
            emu_layout.addWidget(emu_scroll, 1)

            tabs.addTab(emu_page, "Emulators")

        # ── Tab: General (Parental Controls + Playback) ───────────────────────
        general_page = QWidget()
        general_layout = QVBoxLayout(general_page)
        general_layout.setContentsMargins(8, 8, 8, 8)
        general_layout.setSpacing(14)

        # Parental Controls
        pc_box = QGroupBox("Parental Controls")
        pc_layout = QHBoxLayout(pc_box)
        self._pin_status_lbl = QLabel()
        pc_layout.addWidget(self._pin_status_lbl)
        pc_layout.addStretch()
        self._set_pin_btn    = QPushButton("Set PIN…")
        self._change_pin_btn = QPushButton("Change PIN…")
        self._remove_pin_btn = QPushButton("Remove PIN…")
        self._set_pin_btn.clicked.connect(self._do_set_pin)
        self._change_pin_btn.clicked.connect(self._do_change_pin)
        self._remove_pin_btn.clicked.connect(self._do_remove_pin)
        pc_layout.addWidget(self._set_pin_btn)
        pc_layout.addWidget(self._change_pin_btn)
        pc_layout.addWidget(self._remove_pin_btn)
        general_layout.addWidget(pc_box)
        self._refresh_pin_ui()

        # Playback
        playback_box = QGroupBox("Playback")
        playback_layout = QVBoxLayout(playback_box)
        self._autoplay_check = QCheckBox("Auto-play music when a game is selected")
        self._autoplay_check.setChecked(_read_bool_setting(settings, "music_autoplay"))
        playback_layout.addWidget(self._autoplay_check)

        scaling_row = QHBoxLayout()
        scaling_label = QLabel("ScummVM window scaling:")
        self._scaling_combo = QComboBox()
        self._scaling_combo.addItems([
            "",
            "pixel-perfect",
            "integer-1",
            "integer-2",
            "integer-3",
            "bilinear",
            "bicubic",
            "hq2x",
        ])
        current = settings.value("scummvm/scaling_mode", type=str, defaultValue="")
        idx = self._scaling_combo.findText(current)
        self._scaling_combo.setCurrentIndex(max(idx, 0))
        self._scaling_combo.setToolTip(
            "ScummVM --stretch-mode: controls how the game's native resolution "
            "is scaled to the window.\n\n"
            "  (default)     — pixel-perfect: crisp 1:1 scaling\n"
            "  integer-1/2/3 — scale to 1x/2x/3x native resolution\n"
            "  bilinear      — smooth scaling, window can be any size\n"
            "  bicubic       — smoother than bilinear, slightly more blur\n"
            "  hq2x          — high-quality 2x upscale filter\n\n"
            "Use bilinear or bicubic if the game window looks too small."
        )
        scaling_row.addWidget(scaling_label)
        scaling_row.addWidget(self._scaling_combo)
        scaling_row.addStretch()
        playback_layout.addLayout(scaling_row)
        general_layout.addWidget(playback_box)
        general_layout.addStretch()

        tabs.addTab(general_page, "General")

        outer.addWidget(tabs, 1)

        # ── Buttons ───────────────────────────────────────────────────────────
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    # ── internal helpers ──────────────────────────────────────────────────────

    def _open_get_emulators(self) -> None:
        from gui.emulator_check_dialog import EmulatorCheckDialog
        dlg = EmulatorCheckDialog(self)
        dlg.exec()

    def _add_row(self, project_id: str, root: str,
                 zip_source_path: str = "", torrent_path: str = "",
                 show_mature: bool = False) -> None:
        row = _ProjectRow(project_id, root, zip_source_path, torrent_path,
                          show_mature, self._settings, self,
                          zebra=len(self._project_rows) % 2 == 1)
        row.remove_button.clicked.connect(lambda: self._remove_row(row))
        idx = self._rows_layout.count() - 1   # insert before stretch
        self._rows_layout.insertWidget(idx, row)
        self._project_rows.append(row)

    def _remove_row(self, row: _ProjectRow) -> None:
        self._rows_layout.removeWidget(row)
        row.deleteLater()
        self._project_rows.remove(row)

    def _add_project(self) -> None:
        existing_ids = [row.project_id for row in self._project_rows]
        available = [p for p in ALL_PROJECTS if p.id not in existing_ids]
        if not available:
            QMessageBox.information(
                self, "All projects added",
                "All known eXo projects are already in the list."
            )
            return

        # Default parent: parent dir of the first configured project row
        default_parent = ""
        for row in self._project_rows:
            if row.root:
                candidate = os.path.dirname(row.root)
                if os.path.isdir(candidate):
                    default_parent = candidate
                    break
        if not default_parent:
            default_parent = os.path.expanduser("~")

        dlg = _AddProjectDialog(existing_ids, default_parent, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._add_row(dlg.selected_project_id, dlg.root_path, dlg.zip_source_path, dlg.torrent_path)

    def _refresh_pin_ui(self) -> None:
        if has_pin(self._settings):
            self._pin_status_lbl.setText("PIN protection: <b>Enabled</b>")
            self._set_pin_btn.setVisible(False)
            self._change_pin_btn.setVisible(True)
            self._remove_pin_btn.setVisible(True)
        else:
            self._pin_status_lbl.setText("PIN protection: <b>Not set</b>  — adult-content setting is unprotected")
            self._set_pin_btn.setVisible(True)
            self._change_pin_btn.setVisible(False)
            self._remove_pin_btn.setVisible(False)

    def _do_set_pin(self) -> None:
        dlg = PinSetupDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            set_pin(self._settings, dlg.pin)
            unlock_session()
            self._refresh_pin_ui()

    def _do_change_pin(self) -> None:
        verify = PinEntryDialog(self._settings, self)
        if verify.exec() != QDialog.DialogCode.Accepted:
            return
        unlock_session()
        dlg = PinSetupDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            set_pin(self._settings, dlg.pin)
            self._refresh_pin_ui()

    def _do_remove_pin(self) -> None:
        verify = PinEntryDialog(self._settings, self)
        if verify.exec() != QDialog.DialogCode.Accepted:
            return
        ans = QMessageBox.question(
            self, "Remove PIN",
            "Remove the parental control PIN?\n"
            "The adult-content setting will be unprotected.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            clear_pin(self._settings)
            self._refresh_pin_ui()

    def _save(self) -> None:
        projects = [
            {"id": r.project_id, "root": _to_stored_path(r.root)}
            for r in self._project_rows
        ]
        self._settings.setValue("projects", json.dumps(projects))
        for row in self._project_rows:
            self._settings.setValue(
                f"project_{row.project_id}/zip_source_path",
                _to_stored_path(row.zip_source_path),
            )
            self._settings.setValue(
                f"project_{row.project_id}/torrent_path",
                _to_stored_path(row.torrent_path),
            )
            self._settings.setValue(
                f"project_{row.project_id}/show_mature",
                row.show_mature,
            )
        emulators = [
            {"name": r.name, "command": r.command}
            for r in self._emu_config_rows
        ]
        self._settings.setValue("emulators", json.dumps(emulators))
        self._settings.setValue("scummvm/scaling_mode", self._scaling_combo.currentText())
        # Remove legacy individual keys (migration clean-up)
        for _old_key in ("dosbox_staging", "dosbox_x", "dosbox_ece", "scummvm"):
            self._settings.remove(_old_key)
        self._settings.setValue("music_autoplay", self._autoplay_check.isChecked())
        self.accept()
