"""core.launcher — Launch and install eXo collection games on macOS and Linux.

For supported collection types (eXoDOS, eXoWin3x, eXoScummVM, eXoAppleIIGS)
games are launched by the collection's build_launch_argv (core/collections/),
which builds the emulator argv directly in Python without invoking any shell
scripts.

Other collection types fall back to eXo/util/launch_helper.sh.

Install = extract the game's zip archive into the collection's game_data_subdir.
"""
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
