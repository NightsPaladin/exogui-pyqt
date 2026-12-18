"""
core/utils.py — Shared utilities for eXoGUI.
"""
from __future__ import annotations

import os
import sys
from typing import Any


def brew_augmented_path() -> str:
    """Return PATH with Homebrew prefixes prepended (macOS only)."""
    parts = list(os.environ.get("PATH", "").split(os.pathsep))
    if sys.platform == "darwin":
        for prefix in ("/opt/homebrew", "/usr/local"):
            for sub in ("bin", "sbin"):
                p = f"{prefix}/{sub}"
                if os.path.isdir(p) and p not in parts:
                    parts.insert(0, p)
    return os.pathsep.join(parts)


def augment_path_env(env: dict[str, str]) -> dict[str, str]:
    """Return a copy of *env* with Homebrew PATH prepended (macOS only).

    On Linux, returns env unchanged.
    """
    if sys.platform == "darwin":
        new_env = dict(env)
        new_path = brew_augmented_path()
        new_env["PATH"] = new_path
        return new_env
    return dict(env)


def _resolve_dosbox_override(path: str, gamename: str) -> str | None:
    """
    Return the override command for *gamename* from a dosbox override file.

    File format:
        # comment
        <GameName>:<command>
        <GameName>:<family>:<command>   (three-field variant; last field is used)
    """
    if not os.path.isfile(path):
        return None
    try:
        with open(path, errors="replace") as fh:
            for raw in fh:
                line = raw.strip().rstrip("\r")
                if not line or line.startswith("#"):
                    continue
                parts = line.split(":", 2)
                if parts[0].lower() == gamename.lower():
                    return parts[-1]  # last field is always the command
    except OSError:
        return None
    return None


def _iter_text_lines(path: str, *, encoding: str = "utf-8", errors: str = "replace") -> list[str]:
    """Return text lines from an optional collection file, or [] on I/O failure."""
    try:
        with open(path, encoding=encoding, errors=errors) as fh:
            return fh.readlines()
    except OSError:
        return []
