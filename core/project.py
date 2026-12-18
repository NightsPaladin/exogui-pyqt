"""
project.py — ProjectConfig dataclass describing an eXo collection's path
conventions, XML structure, and emulator defaults.

This module holds only the path-layout dataclass and the seven built-in
config instances (``_EXODOS_CONFIG`` … ``_EXOIF_CONFIG``).  Per-collection
behavior (emulator-map loading, XML parsing quirks, launch-argv building,
Lite file selection) lives in :mod:`core.collections` — see
docs/refactor-collections-abc/ for the design.

A third-party or future collection can define its own ProjectConfig (or a
core.collections.Collection subclass) and pass it to GameLibrary / Launcher
at construction time.

Note: All values have been verified against torrent metadata downloads.
eXoWin9x music_subdir, video_subdir, and xml path are strongly inferred
from image subdir naming (Images/Windows 9x confirmed); ScummVM platform
tag inferred from confirmed image/music/xml dir names.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class ProjectConfig:
    """
    Describes the path layout and metadata conventions for one eXo collection.

    Parameters
    ----------
    id : str
        Short machine-readable key, e.g. ``"exodos"`` or ``"exowin3x"``.
    display_name : str
        Human-readable name shown in the UI, e.g. ``"eXoDOS"``.
    platform_tag : str
        Value of ``<Platform>`` in the LaunchBox XML, e.g. ``"MS-DOS"``.
    xml_variants : dict[str, str]
        Mapping of xml_mode → path relative to collection root.
        Must contain at least the key ``"auto"`` as the default.
    image_subdir : str
        Path relative to collection root where per-game artwork lives,
        e.g. ``"Images/MS-DOS"``.
    music_subdir : str
        Path relative to collection root where per-game music lives,
        e.g. ``"Music/MS-DOS"``. May be empty if the collection has no music set.
    video_subdir : str
        Path relative to collection root where per-game videos live,
        e.g. ``"Videos/MS-DOS"``. May be empty if the collection has no video set.
    game_data_subdir : str
        Path relative to collection root where game ZIPs are extracted,
        e.g. ``"eXo/eXoDOS"``.
    scripts_subdir : str
        Path relative to collection root where per-game launch scripts live,
        e.g. ``"eXo/eXoDOS/!dos"``.
    default_emulator : str
        Emulator name used when the per-game emulator map has no entry,
        e.g. ``"dosbox-staging"``.
    detect_marker : str
        Path relative to collection root whose existence identifies this
        project type, e.g. ``"eXo/eXoDOS"``.
    """

    id: str
    display_name: str
    platform_tag: str
    xml_variants: dict          # mode → relative path from collection root
    image_subdir: str           # e.g. "Images/MS-DOS"
    music_subdir: str           # e.g. "Music/MS-DOS"
    video_subdir: str           # e.g. "Videos/MS-DOS"
    game_data_subdir: str       # e.g. "eXo/eXoDOS"
    scripts_subdir: str         # e.g. "eXo/eXoDOS/!dos"
    default_emulator: str       # fallback when emulator map has no entry
    detect_marker: str          # relative path to test for auto-detection
    torrent_name: str = ""      # torrent filename in eXo/util/aria/, e.g. "eXoDOS.torrent"
    gamedata_content_subdir: str = ""  # path to per-game extras ZIPs, e.g. "Content/GameData/eXoDOS"

    def xml_path(self, root: str, xml_mode: str = "auto") -> str:
        """Return the absolute path to the XML file for the given mode."""
        rel = self.xml_variants.get(xml_mode) or self.xml_variants.get("auto", "")
        return os.path.join(root, *rel.replace("\\", "/").split("/"))

    def abs_image_base(self, root: str) -> str:
        return os.path.join(root, *self.image_subdir.split("/"))

    def abs_music_base(self, root: str) -> str:
        if not self.music_subdir:
            return ""
        return os.path.join(root, *self.music_subdir.split("/"))

    def abs_video_base(self, root: str) -> str:
        if not self.video_subdir:
            return ""
        return os.path.join(root, *self.video_subdir.split("/"))

    def abs_game_data(self, root: str) -> str:
        return os.path.join(root, *self.game_data_subdir.split("/"))

    def abs_scripts(self, root: str) -> str:
        return os.path.join(root, *self.scripts_subdir.split("/"))

    def aria_index_path(self, root: str) -> str:
        """Absolute path to the aria2c index file."""
        return os.path.join(root, "eXo", "util", "aria", "index.txt")

    def torrent_path(self, root: str) -> str:
        """Absolute path to the project torrent file, or '' if not configured."""
        if not self.torrent_name:
            return ""
        return os.path.join(root, "eXo", "util", "aria", self.torrent_name)


# ---------------------------------------------------------------------------
# Built-in project configurations
# ---------------------------------------------------------------------------

_EXODOS_CONFIG = ProjectConfig(
    id="exodos",
    display_name="eXoDOS",
    platform_tag="MS-DOS",
    xml_variants={
        "auto":    "Data/Platforms/MS-DOS.xml",
        "all":     "xml/all/MS-DOS.xml",
        "family":  "xml/family/MS-DOS.xml",
        "kidsafe": "xml/kidsafe/MS-DOS.xml",
    },
    image_subdir="Images/MS-DOS",
    music_subdir="Music/MS-DOS",
    video_subdir="Videos/MS-DOS",
    game_data_subdir="eXo/eXoDOS",
    scripts_subdir="eXo/eXoDOS/!dos",
    default_emulator="dosbox-staging",
    detect_marker="eXo/eXoDOS",
    torrent_name="eXoDOS.torrent",
    gamedata_content_subdir="Content/GameData/eXoDOS",
)

_EXOWIN3X_CONFIG = ProjectConfig(
    id="exowin3x",
    display_name="eXoWin3x",
    platform_tag="Windows 3x",
    xml_variants={
        "auto":   "xml/Windows 3x.xml",
        "all":    "xml/Windows 3x.xml",
        "family": "xml/WinFAMILY.xml",
    },
    image_subdir="Images/Windows 3x",
    music_subdir="Music/Windows 3x",
    video_subdir="Videos/Windows 3x",
    game_data_subdir="eXo/eXoWin3x",
    scripts_subdir="eXo/eXoWin3x/!win3x",
    default_emulator="dosbox-staging",  # ECE not available on macOS/Linux; staging is the fallback
    detect_marker="eXo/eXoWin3x",
    torrent_name="eXoWin3x.torrent",
)

_EXOSCUMMVM_CONFIG = ProjectConfig(
    id="exoscummvm",
    display_name="eXoScummVM",
    platform_tag="ScummVM",
    xml_variants={
        "auto":   "xml/all/ScummVM.xml",
        "all":    "xml/all/ScummVM.xml",
        "family": "xml/family/ScummVM.xml",
    },
    image_subdir="Images/ScummVM",
    music_subdir="Music/ScummVM",
    video_subdir="",
    game_data_subdir="eXo/eXoScummVM",
    scripts_subdir="eXo/eXoScummVM/!ScummVM",
    default_emulator="scummvm",
    detect_marker="eXo/eXoScummVM",
    torrent_name="eXoScummVM.torrent",
)

_EXOWIN9X_CONFIG = ProjectConfig(
    id="exowin9x",
    display_name="eXoWin9x",
    platform_tag="Windows 9x",
    xml_variants={
        "auto":   "xml/all/Windows 9x.xml",
        "all":    "xml/all/Windows 9x.xml",
        "family": "xml/family/Windows 9x.xml",
    },
    image_subdir="Images/Windows 9x",
    music_subdir="Music/Windows 9x",
    video_subdir="Videos/Windows 9x",
    game_data_subdir="eXo/eXoWin9x",
    scripts_subdir="eXo/eXoWin9x/!win9x",
    default_emulator="wine",
    detect_marker="eXo/eXoWin9x",
    torrent_name="eXoWin9x.torrent",
)

_EXOAPPLEIIGS_CONFIG = ProjectConfig(
    id="exoappleiigs",
    display_name="eXoAppleIIGS",
    platform_tag="Apple IIGS",
    xml_variants={
        "auto":   "xml/all/Apple IIGS.xml",
        "all":    "xml/all/Apple IIGS.xml",
        "family": "xml/family/Apple IIGS.xml",
    },
    image_subdir="Images/Apple IIGS",
    music_subdir="Music/Apple IIGS",
    video_subdir="",
    game_data_subdir="eXo/eXoAppleIIGS",
    scripts_subdir="eXo/eXoAppleIIGS/!appleiigs",
    default_emulator="gsplus",
    detect_marker="eXo/eXoAppleIIGS",
    torrent_name="eXoAppleIIGS.torrent",
)

_EXODREAMM_CONFIG = ProjectConfig(
    id="exodreamm",
    display_name="eXoDREAMM",
    platform_tag="DREAMM",
    xml_variants={
        "auto":   "xml/all/DREAMM.xml",
        "all":    "xml/all/DREAMM.xml",
        "family": "xml/family/DREAMM.xml",
    },
    image_subdir="Images/DREAMM",
    music_subdir="Music/DREAMM",
    video_subdir="Videos/DREAMM",
    game_data_subdir="eXo/eXoDREAMM",
    scripts_subdir="eXo/eXoDREAMM/!DREAMM",
    default_emulator="dreamm",
    detect_marker="eXo/eXoDREAMM",
    torrent_name="eXoDREAMM.torrent",
)

_EXOIF_CONFIG = ProjectConfig(
    id="exoif",
    display_name="eXoIF",
    platform_tag="Interactive Fiction",
    xml_variants={
        "auto":   "xml/all/Interactive Fiction.xml",
        "all":    "xml/all/Interactive Fiction.xml",
        "family": "xml/family/Interactive Fiction.xml",
    },
    image_subdir="Images/Interactive Fiction",
    music_subdir="Music/Interactive Fiction",
    video_subdir="",
    game_data_subdir="eXo/eXoIF",
    scripts_subdir="eXo/eXoIF/!IF",
    default_emulator="frotz",
    detect_marker="eXo/eXoIF",
    torrent_name="eXoIF.torrent",
)

# Backward-compat: these names now resolve to Collection instances
# (see core/collections/).  The ProjectConfig constants above are unchanged;
# EXODOS et al. are re-exported lazily via PEP 562 __getattr__ to avoid a
# circular import (core.collections imports core.project).
_COLLECTION_NAMES = frozenset({
    "ALL_PROJECTS",
    "EXOAPPLEIIGS",
    "EXODOS",
    "EXODREAMM",
    "EXOIF",
    "EXOSCUMMVM",
    "EXOWIN3X",
    "EXOWIN9X",
    "detect_project",
    "get_project",
})


def __getattr__(name: str) -> Any:  # PEP 562 lazy re-export; type: object defeated consumers
    if name in _COLLECTION_NAMES:
        import core.collections
        return getattr(core.collections, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _COLLECTION_NAMES)
