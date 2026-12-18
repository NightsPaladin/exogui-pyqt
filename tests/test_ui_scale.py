"""Tests for gui.ui_scale — tier mapping, startup factor, persistence."""

from __future__ import annotations

import sys

import pytest

from gui import ui_scale


@pytest.fixture(autouse=True)
def _tmp_ini(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_scale, "INI_PATH", tmp_path / "exogui.ini")


# ── auto tiering ──────────────────────────────────────────────────────────────

def test_auto_tier_thresholds():
    assert ui_scale.auto_tier(1080) == 1.0    # plain 1080p
    assert ui_scale.auto_tier(1440) == 1.0    # 1440p / Retina "looks like"
    assert ui_scale.auto_tier(1699) == 1.0
    assert ui_scale.auto_tier(1700) == 1.5    # 4K in a more-space mode
    assert ui_scale.auto_tier(1999) == 1.5
    assert ui_scale.auto_tier(2000) == 2.0    # 4K at 100% OS scaling
    assert ui_scale.auto_tier(4320) == 2.0    # 8K — capped


# ── startup factor for QT_SCALE_FACTOR ────────────────────────────────────────

def test_env_factor_explicit_override():
    ui_scale.save_setting("1.5")
    assert ui_scale.env_factor() == 1.5


def test_env_factor_clamps_to_steps():
    ui_scale.save_setting("9")
    assert ui_scale.env_factor() == ui_scale.STEP_FACTORS[-1]
    ui_scale.save_setting("0.1")
    assert ui_scale.env_factor() == ui_scale.STEP_FACTORS[0]


def test_env_factor_garbage_ignored():
    ui_scale.save_setting("banana")
    assert ui_scale.env_factor() is None


def test_env_factor_auto_macos_uses_screen_probe(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(ui_scale, "_macos_primary_height", lambda: 2160.0)
    assert ui_scale.env_factor() == 2.0


def test_env_factor_auto_macos_probe_failure_falls_back(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(ui_scale, "_macos_primary_height", lambda: None)
    ui_scale.save_auto_factor(1.5)
    assert ui_scale.env_factor() == 1.5


def test_env_factor_auto_non_macos_uses_stored_value(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert ui_scale.env_factor() is None      # nothing stored yet → unscaled
    ui_scale.save_auto_factor(2.0)
    assert ui_scale.env_factor() == 2.0


# ── persistence round-trips ───────────────────────────────────────────────────

def test_setting_roundtrip():
    assert ui_scale.load_setting() == ui_scale.AUTO
    ui_scale.save_setting("1.25")
    assert ui_scale.load_setting() == "1.25"
    ui_scale.save_setting(ui_scale.AUTO)
    assert ui_scale.load_setting() == ui_scale.AUTO


def test_stored_auto_factor_defaults_to_one():
    assert ui_scale.stored_auto_factor() == 1.0
