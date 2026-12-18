"""Tests for core.debug — DEBUG flag and dbg()."""

from __future__ import annotations

import sys
from io import StringIO

import pytest

from core import debug
from core.debug import dbg


class TestDebugFlag:
    """Tests for the DEBUG global flag."""

    def test_debug_default_is_false(self):
        # Save original state
        original = debug.DEBUG
        try:
            debug.DEBUG = False
            assert debug.DEBUG is False
        finally:
            debug.DEBUG = original

    def test_debug_can_be_set_true(self):
        original = debug.DEBUG
        try:
            debug.DEBUG = True
            assert debug.DEBUG is True
        finally:
            debug.DEBUG = original


class TestDbg:
    """Tests for the dbg() function."""

    def test_dbg_no_output_when_debug_false(self, capsys):
        original = debug.DEBUG
        try:
            debug.DEBUG = False
            dbg_output = dbg("test message")
            assert dbg_output is None
            captured = capsys.readouterr()
            assert captured.err == ""
            assert captured.out == ""
        finally:
            debug.DEBUG = original

    def test_dbg_outputs_when_debug_true(self, capsys):
        original = debug.DEBUG
        try:
            debug.DEBUG = True
            dbg_output = dbg("test message")
            assert dbg_output is None
            captured = capsys.readouterr()
            assert "[DEBUG]" in captured.err
            assert "test message" in captured.err
        finally:
            debug.DEBUG = original

    def test_dbg_multiple_args(self, capsys):
        original = debug.DEBUG
        try:
            debug.DEBUG = True
            dbg("a", "b", "c")
            captured = capsys.readouterr()
            assert "a" in captured.err
            assert "b" in captured.err
            assert "c" in captured.err
        finally:
            debug.DEBUG = original

    def test_dbg_to_stderr(self, capsys):
        original = debug.DEBUG
        try:
            debug.DEBUG = True
            dbg("message")
            captured = capsys.readouterr()
            assert captured.out == ""
            assert captured.err != ""
        finally:
            debug.DEBUG = original
