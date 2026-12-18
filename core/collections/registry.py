"""Registry — the 7 built-in collection instances, lookup, and detection."""

from __future__ import annotations

import os
from typing import Optional

from .base import Collection
from .exoappleiigs import eXoAppleIIGS
from .exodos import eXoDOS
from .exodreamm import eXoDREAMM
from .exoif import eXoIF
from .exoscummvm import eXoScummVM
from .exowin3x import eXoWin3x
from .exowin9x import eXoWin9x

EXODOS = eXoDOS()
EXOWIN3X = eXoWin3x()
EXOSCUMMVM = eXoScummVM()
EXOWIN9X = eXoWin9x()
EXOAPPLEIIGS = eXoAppleIIGS()
EXODREAMM = eXoDREAMM()
EXOIF = eXoIF()

ALL_PROJECTS: list[Collection] = [
    EXODOS, EXOWIN3X, EXOSCUMMVM, EXOWIN9X,
    EXOAPPLEIIGS, EXODREAMM, EXOIF,
]

_BY_ID = {c.config.id: c for c in ALL_PROJECTS}


def get_project(project_id: str) -> Collection | None:
    """Return the Collection for *project_id*, or None if unknown."""
    return _BY_ID.get(project_id)


def detect_project(root: str) -> Collection | None:
    """
    Auto-detect which project type lives at *root* by checking for known
    marker paths.  Returns the first match or None.
    """
    for c in ALL_PROJECTS:
        marker = os.path.join(root, *c.config.detect_marker.split("/"))
        if os.path.isdir(marker):
            return c
    return None
