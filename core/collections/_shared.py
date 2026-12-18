"""Shared low-level helpers for the native launch layer."""

from __future__ import annotations

from .base import _load_macos_emu_map

__all__ = ["_map_to_macos"]


def _map_to_macos(cmd: str) -> str | None:
    """Translate a Linux/Windows emulator command to its macOS equivalent.

    Returns the macOS emulator name, or None if the command maps to
    "unavailable" or is not listed in emulator_macos_map.txt.
    """
    mapped = _load_macos_emu_map().get(cmd)
    return None if (mapped is None or mapped == "unavailable") else mapped
