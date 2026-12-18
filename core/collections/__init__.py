"""core.collections — Collection ABC + the 7 built-in eXo collections.

See docs/refactor-collections-abc/ for the design rationale.
"""

from .base import Collection
from .registry import (
    ALL_PROJECTS,
    EXOAPPLEIIGS,
    EXODOS,
    EXODREAMM,
    EXOIF,
    EXOSCUMMVM,
    EXOWIN3X,
    EXOWIN9X,
    detect_project,
    get_project,
)

__all__ = [
    "Collection",
    "ALL_PROJECTS",
    "get_project",
    "detect_project",
    "EXODOS",
    "EXOWIN3X",
    "EXOSCUMMVM",
    "EXOWIN9X",
    "EXOAPPLEIIGS",
    "EXODREAMM",
    "EXOIF",
]
