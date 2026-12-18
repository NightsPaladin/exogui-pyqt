"""Shared normalization helper: accept a Collection, ProjectConfig, or None."""

from __future__ import annotations

from core.collections.base import Collection
from core.collections.registry import EXODOS, get_project
from core.project import ProjectConfig


def as_collection(config: Collection | ProjectConfig | None) -> Collection:
    """Normalize a collection reference to a :class:`Collection` instance.

    - ``Collection``  → returned as-is
    - ``None``        → the default eXoDOS collection
    - ``ProjectConfig`` → the registered Collection for its id (or None)
    """
    if isinstance(config, Collection):
        return config
    if config is None:
        return EXODOS
    if isinstance(config, ProjectConfig):
        proj = get_project(config.id)
        if proj is None:
            raise ValueError(f"No Collection registered for project id {config.id!r}")
        return proj
    raise TypeError(f"Expected Collection, ProjectConfig, or None; got {type(config).__name__}")
