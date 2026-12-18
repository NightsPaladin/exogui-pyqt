"""gui.main_window — Main application window (multi-project aware).

Re-exports from the main_window package for backward compatibility.
"""
from gui.main_window.loading import LoadingWidget, _LibraryLoaderThread
from gui.main_window.projects import SettingsDialog, _AddProjectDialog, _EmulatorConfigRow, _ProjectRow
from gui.main_window.window import APP_NAME, APP_VERSION, WINDOW_H, WINDOW_W, MainWindow

__all__ = [
    "MainWindow", "APP_NAME", "APP_VERSION", "WINDOW_W", "WINDOW_H",
    "LoadingWidget", "_LibraryLoaderThread",
    "SettingsDialog", "_ProjectRow", "_AddProjectDialog", "_EmulatorConfigRow",
]
