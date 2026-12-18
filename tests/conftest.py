"""Shared fixtures for eXoGUI tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture
def tmp_project(tmp_path: Path) -> Path:
    """Create a temporary directory with a minimal eXo collection structure."""
    (tmp_path / "eXo" / "eXoDOS").mkdir(parents=True)
    (tmp_path / "xml").mkdir()
    (tmp_path / "Images").mkdir()
    (tmp_path / "Music").mkdir()
    (tmp_path / "Videos").mkdir()
    (tmp_path / "Data").mkdir()
    return tmp_path


@pytest.fixture
def tmp_torrent(tmp_path: Path) -> Path:
    """Create a minimal valid .torrent file (bencoded) for testing."""
    torrent_dict = {
        b"announce": b"http://example.com/announce",
        b"info": {
            b"name": b"test-project",
            b"files": _make_torrent_files(),
        },
        b"created by": b"test",
    }
    torrent = _bencode(torrent_dict)
    torrent_path = tmp_path / "test.torrent"
    torrent_path.write_bytes(torrent)
    return torrent_path


def _make_torrent_files() -> list:
    """Return the list of file entries for the torrent info dict."""
    return [
        {b"length": 1024, b"path": [b"Content", b"IFBooks.zip"]},
        {b"length": 2048, b"path": [b"Content", b"LaunchBox.zip"]},
        {b"length": 512, b"path": [b"Content", b"GameData", b"eXoDOS", b"game.zip"]},
        {b"length": 256, b"path": [b"Content", b"Dependencies", b"vc_redist.exe"]},
        {b"length": 4096, b"path": [b"Content", b"Magazines.zip"]},
        {b"length": 128, b"path": [b"eXo", b"util", b"unzip.exe"]},
        {b"length": 8192, b"path": [b"eXo", b"util", b"util.zip"]},
        {b"length": 300, b"path": [b"eXo", b"eXoDOS", b"SomeGame (1995).zip"]},
        {b"length": 150, b"path": [b"README.txt"]},
        {b"length": 200, b"path": [b"catalogue.pdf"]},
        {b"length": 50, b"path": [b"setup.bat"]},
        {b"length": 75, b"path": [b"installer.exe"]},
        {b"length": 100, b"path": [b"VERSION"]},
    ]


def _bencode(val) -> bytes:
    """Minimal bencode encoder for constructing test torrents."""
    if isinstance(val, int):
        return f"i{val}e".encode()
    if isinstance(val, bytes):
        return f"{len(val)}:".encode() + val
    if isinstance(val, str):
        return _bencode(val.encode("utf-8"))
    if isinstance(val, list):
        return b"l" + b"".join(_bencode(v) for v in val) + b"e"
    if isinstance(val, dict):
        items = sorted(val.items())
        return b"d" + b"".join(_bencode(k) + _bencode(v) for k, v in items) + b"e"
    raise TypeError(f"Unsupported type: {type(val)}")


@pytest.fixture
def tmp_index_txt(tmp_path: Path) -> Path:
    """Create a minimal index.txt for testing.

    Format: <number>:<filename_or_path>:<size_string> (<bytes>)
    """
    lines = [
        "1:Game A (1990).zip:10 MiB (10485760)\n",
        "2:Game B (1991).zip:20 MiB (20971520)\n",
        "8:./GameData/eXoDOS/Game A (1990).zip:1 MiB (1048576)\n",
        "9:./GameData/eXoDOS/Game B (1991).zip:2 MiB (2097152)\n",
        "10:No Media Game (1992).zip:500 KiB (512000)\n",
        "11:./GameData/eXoDOS/No Media Game (1992).zip:500 KiB (512000)\n",
        "12:Content/IFBooks.zip:5.9GiB (6,436,799,422)\n",
        "13:README.txt:150 B (150)\n",
        "14:catalogue.pdf:200 B (200)\n",
    ]
    index_path = tmp_path / "index.txt"
    index_path.write_text("".join(lines))
    return index_path
