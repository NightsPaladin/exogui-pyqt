"""core.collections — Collection ABC + the 6 built-in eXo collections.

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
    "EXOAPPLEIIGS",
    "EXODREAMM",
    "EXOIF",
]
