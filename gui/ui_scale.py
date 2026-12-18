"""
ui_scale.py — screen-size aware UI scaling with a user override.

The size lever is Qt's QT_SCALE_FACTOR environment variable, which Qt reads
only during platform initialisation, so it must be exported before the
QApplication is created.  It multiplies the effective device pixel ratio and
therefore scales every widget, QSS pixel size, font and pixmap physically on
screen.  (https://doc.qt.io/qt-6/highdpi.html#qt-scale-factor)

Because the value is fixed at startup, the status-bar picker persists the
choice in exogui.ini and then offers to restart the app.

exogui.ini keys:
    scale        "auto" (default) or an explicit factor such as "1.5"
    auto_factor  the factor Auto resolved to during the last Qt session;
                 consumed at startup on platforms without a pre-Qt screen
                 probe (first launch runs unscaled, later ones are scaled)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

INI_PATH = Path(__file__).resolve().parent.parent / "exogui.ini"

AUTO = "auto"
# Picker steps, loosely following the Windows scaling menu.
STEP_FACTORS = (0.75, 0.9, 1.0, 1.1, 1.25, 1.4, 1.5, 1.75, 2.0, 2.5)


def _settings():
    from PyQt6.QtCore import QSettings
    return QSettings(str(INI_PATH), QSettings.Format.IniFormat)


def auto_tier(logical_height: float) -> float:
    """
    Map the screen's logical (device-independent) height to a scale factor.

    With sensible OS scaling the logical height stays around 1080–1440 even
    on 4K panels (the OS already made things bigger via the device pixel
    ratio).  A much larger logical height means the UI renders physically
    small — e.g. a 4K desktop left at 100% OS scaling.
    """
    if logical_height >= 2000:    # 4K/8K desktops left unscaled by the OS
        return 2.0
    if logical_height >= 1700:    # 4K in a "more space" mode
        return 1.5
    return 1.0


def _macos_primary_height() -> float | None:
    """Primary screen height in points (≈ Qt logical px at scale 1), pre-Qt."""
    try:
        from AppKit import NSScreen  # type: ignore[import]
        screens = list(NSScreen.screens())
        for scr in screens:                        # primary screen: origin (0, 0)
            if scr.frame().origin.y == 0:
                return float(scr.frame().size.height)
        return float(screens[0].frame().size.height) if screens else None
    except Exception:
        return None


def env_factor() -> float | None:
    """
    Factor for main.py to export as QT_SCALE_FACTOR before QApplication, or
    None to leave the environment untouched.
    """
    s = _settings()
    raw = str(s.value("scale", AUTO) or AUTO).strip().lower()
    if raw != AUTO:
        try:
            f = float(raw)
        except ValueError:
            return None
        return min(max(f, STEP_FACTORS[0]), STEP_FACTORS[-1])
    if sys.platform == "darwin":
        h = _macos_primary_height()
        if h is not None:
            return auto_tier(h)
    # shortcut: on non-macOS platforms the Auto tier is resolved by Qt once a
    # session is running and persisted to auto_factor; a first launch stays unscaled.
    try:
        stored = str(s.value("auto_factor", "") or "").strip()
        return float(stored) if stored else None
    except ValueError:
        return None


def applied_factor() -> float:
    """The scale factor this process was started with (1.0 if unscaled)."""
    try:
        return float(os.environ.get("QT_SCALE_FACTOR", "1"))
    except ValueError:
        return 1.0


def load_setting() -> str:
    """Persisted user choice: "auto" or a factor string such as "1.5"."""
    return str(_settings().value("scale", AUTO) or AUTO).strip().lower()


def save_setting(value: str) -> None:
    s = _settings()
    s.setValue("scale", value)
    s.sync()


def stored_auto_factor() -> float:
    """What Auto last resolved to (1.0 when unknown)."""
    try:
        return float(str(_settings().value("auto_factor", "") or "")) or 1.0
    except ValueError:
        return 1.0


def save_auto_factor(factor: float) -> None:
    s = _settings()
    s.setValue("auto_factor", f"{factor:g}")
    s.sync()


def restart(target: float) -> None:
    """Spawn a fresh instance that uses *target*, then quit this one."""
    import subprocess
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, *sys.argv[1:]]
    else:
        main_py = str(Path(__file__).resolve().parent.parent / "main.py")
        cmd = [sys.executable, main_py, *sys.argv[1:]]
    # start_new_session so the child survives this process's exit; the env
    # override guarantees the child scales correctly even if the ini write
    # and the child's first read race.
    subprocess.Popen(
        cmd,
        start_new_session=True,
        env={**os.environ, "QT_SCALE_FACTOR": f"{target:g}"},
    )
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None:
        app.quit()
