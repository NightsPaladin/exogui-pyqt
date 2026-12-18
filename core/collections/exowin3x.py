"""eXoWin3x collection — Windows 3.x games via DOSBox Staging."""

from __future__ import annotations

from core.project import _EXOWIN3X_CONFIG

from ._dosbox import DOSBoxMixin
from .base import Collection


class eXoWin3x(DOSBoxMixin, Collection):  # noqa: N801
    config = _EXOWIN3X_CONFIG

    @property
    def can_native_launch(self) -> bool:
        return True
