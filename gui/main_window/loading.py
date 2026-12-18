"""Loading overlay and background library loader thread."""

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from core import game_library
from gui import themes


class LoadingWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._label = QLabel("Loading…")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._sub = QLabel("")
        self._sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._bar = QProgressBar()
        self._bar.setRange(0, 0)
        self._bar.setFixedWidth(300)

        layout.addWidget(self._label)
        layout.addWidget(self._sub)
        layout.addWidget(self._bar, 0, Qt.AlignmentFlag.AlignCenter)

        self._apply_theme()

    def _apply_theme(self) -> None:
        t = themes.current()
        self.setStyleSheet(f"background:{t.bg_window};")
        self._label.setStyleSheet(
            f"color:{t.text_hi}; font-size:18px; font-weight:bold;"
        )
        self._sub.setStyleSheet(f"color:{t.text_med}; font-size:13px;")
        self._bar.setStyleSheet(
            f"QProgressBar {{ background:{t.bg_input}; border:1px solid {t.border};"
            f" border-radius:4px; color:{t.text_on_accent}; }}"
            f"QProgressBar::chunk {{ background:{t.accent}; border-radius:4px; }}"
        )

    def set_label(self, text: str) -> None:
        self._label.setText(text)

    def set_status(self, text: str) -> None:
        self._sub.setText(text)


# ── background library loader ─────────────────────────────────────────────────

class _LibraryLoaderThread(QThread):
    """
    Runs GameLibrary.load() on a worker thread so the UI stays responsive.

    Emits finished(library, project_id) on success or error(message, project_id)
    on failure.  parent should be the MainWindow so Qt owns the lifetime.
    """

    loaded:     pyqtSignal = pyqtSignal(object, str)   # (GameLibrary, project_id)
    load_error: pyqtSignal = pyqtSignal(str,    str)    # (message,     project_id)

    def __init__(self, library, project_id: str, force_reload: bool = False, parent=None):
        super().__init__(parent)
        self._library      = library
        self._project_id   = project_id
        self._force_reload = force_reload

    def run(self) -> None:
        try:
            self._library.load(force_reload=self._force_reload,
                               should_stop=self.isInterruptionRequested)
            self.loaded.emit(self._library, self._project_id)
        except game_library.LoadAbortedError:
            # App is closing: emit nothing; QThread.finished lets the window's
            # shutdown hook reap us before teardown (running QThreads abort()).
            pass
        except Exception as exc:
            self.load_error.emit(str(exc), self._project_id)
