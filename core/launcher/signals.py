"""Signal carrier classes for launcher task communication."""

from PyQt6.QtCore import QObject, pyqtSignal


class LaunchSignals(QObject):
    started  = pyqtSignal(str)          # game_id
    finished = pyqtSignal(str, int)     # game_id, return_code
    error    = pyqtSignal(str, str)     # game_id, message


class InstallSignals(QObject):
    progress = pyqtSignal(str, int, int)    # game_id, current, total
    finished = pyqtSignal(str, bool, str)   # game_id, success, message


class FetchSignals(QObject):
    """Signals for FetchTask (acquire ZIP then extract)."""
    phase_changed = pyqtSignal(str, str)        # game_id, phase label
    progress      = pyqtSignal(str, int, int)   # game_id, current, total (bytes or files)
    finished      = pyqtSignal(str, bool, str)  # game_id, success, message
    cancelled     = pyqtSignal(str)             # game_id


class LiteDownloadSignals(QObject):
    """Signals for LiteDownloadTask (download + install the Lite metadata set)."""
    phase     = pyqtSignal(str)         # phase description
    progress  = pyqtSignal(int, int)    # current, total (% or file count)
    finished  = pyqtSignal(bool, str)   # success, message
    cancelled = pyqtSignal()
