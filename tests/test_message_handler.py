"""Tests for the Qt message handler installed by main.py.

PyQt aborts the whole process (qFatal) if the installed message handler
raises or returns non-None, so these pin down that it never does.
Regression for the 1.25-scale popup crash on macOS.
"""

from __future__ import annotations

import contextlib

import pytest
from PyQt6.QtCore import QtMsgType, qInstallMessageHandler

import core.debug as dbg
import main


@pytest.fixture
def handler():
    main._install_qt_message_handler()
    h = qInstallMessageHandler(None)      # grab it, revert to Qt default
    qInstallMessageHandler(h)             # keep it installed as before
    assert h is not None
    return h


class _Ctx:
    def __init__(self, category):
        self.category = category


def test_never_raises_on_bytes_category(handler, capsys):
    # PyQt hands `category` through as-is; cocoa can deliver bytes.
    # The old handler did cat.startswith(str) on bytes -> TypeError -> qFatal.
    assert handler(QtMsgType.QtWarningMsg, _Ctx(b"qt.qpa.window"), "boom") is None
    assert "boom" in capsys.readouterr().err


def test_never_raises_on_missing_or_none_category(handler):
    class Bare:
        pass
    assert handler(QtMsgType.QtWarningMsg, Bare(), "x") is None
    assert handler(QtMsgType.QtCriticalMsg, _Ctx(None), "x") is None


def test_never_raises_when_stderr_is_broken(handler):
    class Broken:
        def write(self, *_a): raise OSError("stderr gone")
    with contextlib.redirect_stderr(Broken()):
        assert handler(QtMsgType.QtWarningMsg, _Ctx("qt.qpa.window"), "x") is None


def test_accessibility_warnings_are_swallowed(handler, capsys):
    handler(QtMsgType.QtWarningMsg, _Ctx("qt.accessibility.table"), "cell noise")
    assert capsys.readouterr().err == ""


def test_debug_mode_prints_all_with_category(handler, capsys, monkeypatch):
    monkeypatch.setattr(dbg, "DEBUG", True)
    handler(QtMsgType.QtInfoMsg, _Ctx(b"qt.multimedia.ffmpeg"), "hello")
    assert "[Qt/qt.multimedia.ffmpeg] hello" in capsys.readouterr().err
