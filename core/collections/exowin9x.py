"""eXoWin9x collection — Windows 9x games (Wine fallback).

Lite-mode Content/ inventory (derived from eXoWin9x.torrent, 673 files):

  LITE  Content/!Win9Xmetadata.zip   8,390,235,386  (launch scripts)
  NOT   Content/LaunchBox.zip           797,771,765  (Windows frontend)
  LITE  Content/XOWin9xMetadata.zip   4,589,061,615  (images + XML)
  NOT   eXo/eXoWin9x/*                ~175 GB          (per-game ZIPs)
  LITE  eXo/util/utilWin9x.zip        2,539,697,937  (emulators + util)
  LITE  eXo/util/unzip.exe                  242,688  (excluded: .exe)
  LITE  eXoWin9x 1994-1996 Manual.pdf    27,090,262  (root readme)
  LITE  eXoWin9x 1994-1996 ReadMe.txt        30,414  (root readme)

No per-game data dir or Windows runtimes in Content/ — the generic rule
applies verbatim.
"""

from core.project import _EXOWIN9X_CONFIG
from core.torrent import default_is_lite

from .base import Collection


class eXoWin9x(Collection):  # noqa: N801
    config = _EXOWIN9X_CONFIG

    @property
    def can_native_launch(self) -> bool:
        return False

    def is_lite_file(self, parts: list[str]) -> bool:
        return default_is_lite(parts)
