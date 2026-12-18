"""Shutdown-safety regression for the library loader thread.

Destroying a QThread while it is running makes Qt qFatal -> SIGABRT
("QThread: Destroyed while thread '' is still running"), which crashed the
app whenever quit coincided with a library load/refresh.  GameLibrary.load
now honours should_stop and _LibraryLoaderThread exits silently on
LoadAbortedError, so the app can always reap the thread before teardown.
"""

from __future__ import annotations

import threading
import time

import pytest
from PyQt6.QtCore import QCoreApplication

from core.game_library import GameLibrary, LoadAbortedError
from core.project import _EXODOS_CONFIG
from gui.main_window.loading import _LibraryLoaderThread


@pytest.fixture(scope="module")
def qapp():
    return QCoreApplication.instance() or QCoreApplication([])


def _build_library(tmp_path) -> GameLibrary:
    xml_dir = tmp_path / "Data" / "Platforms"
    xml_dir.mkdir(parents=True)
    (xml_dir / "MS-DOS.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<LaunchBox DataVersion="14.1"/>'
    )
    return GameLibrary(str(tmp_path), xml_mode="auto", config=_EXODOS_CONFIG)


def test_load_raises_load_aborted_when_stop_requested(qapp, tmp_path):
    lib = _build_library(tmp_path)
    with pytest.raises(LoadAbortedError):
        lib.load(force_reload=True, should_stop=lambda: True)


def test_load_untouched_without_should_stop(qapp, tmp_path):
    lib = _build_library(tmp_path)  # old call signature still works
    lib.load(force_reload=True)
    assert lib.games == []


class _SlowLib:
    """Stand-in library whose load blocks until should_stop fires."""

    def __init__(self):
        self.started = threading.Event()
        self.aborted = threading.Event()

    def load(self, force_reload=False, should_stop=None):
        self.started.set()
        while True:
            if should_stop is not None and should_stop():
                self.aborted.set()
                raise LoadAbortedError()
            time.sleep(0.01)


def test_loader_thread_exits_promptly_on_interruption(qapp):
    lib = _SlowLib()
    emitted: list = []
    thread = _LibraryLoaderThread(lib, "proj")
    thread.loaded.connect(lambda *a: emitted.append(("loaded", a)))
    thread.load_error.connect(lambda *a: emitted.append(("error", a)))

    thread.start()
    assert lib.started.wait(5), "load never started"
    thread.requestInterruption()

    assert thread.wait(5000), "loader thread did not stop"
    assert not thread.isRunning()
    assert lib.aborted.is_set()
    assert emitted == [], "aborted load must emit no signals"
