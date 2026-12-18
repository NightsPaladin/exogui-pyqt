"""core.launcher — Launch and install eXo collection games on macOS and Linux."""
from core.launcher.fetch import FetchTask, LiteDownloadTask, SetupTask
from core.launcher.launcher import Launcher
from core.launcher.signals import (
    FetchSignals,
    InstallSignals,
    LaunchSignals,
    LiteDownloadSignals,
)
from core.launcher.tasks import (
    InstallTask,
    LaunchTask,
    NativeLaunchTask,
    UninstallTask,
)

__all__ = [
    "NativeLaunchTask", "LaunchTask", "InstallTask", "UninstallTask",
    "FetchTask", "SetupTask", "LiteDownloadTask",
    "LaunchSignals", "InstallSignals", "FetchSignals", "LiteDownloadSignals",
    "Launcher",
]
