"""eXoDOS collection — MS-DOS games via DOSBox Staging.

DOSBox argv construction (build_launch_argv + helpers) lives in
:class:`~core.collections._dosbox.DOSBoxMixin`; both eXoDOS and eXoWin3x use it.
"""

from __future__ import annotations

from core.project import _EXODOS_CONFIG

from ._dosbox import DOSBoxMixin
from .base import Collection


class eXoDOS(DOSBoxMixin, Collection):  # noqa: N801
    config = _EXODOS_CONFIG

    @property
    def can_native_launch(self) -> bool:
        return True
