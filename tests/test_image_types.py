"""Gap 1: Icon and Poster image categories are indexed and used as cover art."""

from __future__ import annotations

import os

import pytest

from core.game_library import (
    _COVER_IMAGE_TYPES,
    _DETAIL_GALLERY_IMAGE_TYPES,
    IMAGE_TYPES,
    GameLibrary,
)
from core.project import _EXOIF_CONFIG

XML_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<LaunchBox DataVersion="14.1">
  <Game>
    <ID>1</ID>
    <Title>Test Game</Title>
    <SortTitle>Test Game</SortTitle>
    <ApplicationPath>eXo\\eXoIF\\!IF\\testgame\\Test Game (1995).bat</ApplicationPath>
    <RootFolder>eXo\\eXoIF\\!IF\\testgame</RootFolder>
    <Platform>Interactive Fiction</Platform>
    <Genre>Adventure</Genre>
    <ReleaseDate>1995-01-01</ReleaseDate>
    <PlayMode>Single Player</PlayMode>
  </Game>
</LaunchBox>
"""


def _make_game(lib: GameLibrary):
    for game in lib.games:
        if game.title == "Test Game":
            return game
    return None


def _build_library(root: str) -> GameLibrary:
    lib = GameLibrary(root, xml_mode="auto", config=_EXOIF_CONFIG)
    lib.load(force_reload=True)
    return lib


class TestIconPosterTypes:
    def test_icon_in_image_types(self):
        assert IMAGE_TYPES["icon"] == "Icon"

    def test_poster_in_image_types(self):
        assert IMAGE_TYPES["poster"] == "Poster"

    def test_poster_is_cover_type(self):
        assert "poster" in _COVER_IMAGE_TYPES

    def test_icon_is_cover_type(self):
        assert "icon" in _COVER_IMAGE_TYPES

    def test_poster_in_gallery(self):
        assert "poster" in _DETAIL_GALLERY_IMAGE_TYPES

    def test_icon_in_gallery(self):
        assert "icon" in _DETAIL_GALLERY_IMAGE_TYPES


class TestPosterResolution:
    def test_poster_image_indexed(self, tmp_path):
        root = str(tmp_path)
        xml_dir = os.path.join(root, "xml", "all")
        os.makedirs(xml_dir)
        with open(os.path.join(xml_dir, "Interactive Fiction.xml"), "w") as f:
            f.write(XML_TEMPLATE)
        img_dir = os.path.join(root, "Images", "Interactive Fiction", "Poster")
        os.makedirs(img_dir)
        with open(os.path.join(img_dir, "Test Game (1995).png"), "wb") as f:
            f.write(b"\x89PNG\r\n")

        lib = _build_library(root)
        game = _make_game(lib)
        assert game is not None
        assert game.image_paths.get("poster") == os.path.join(
            img_dir, "Test Game (1995).png"
        )

    def test_icon_image_indexed(self, tmp_path):
        root = str(tmp_path)
        xml_dir = os.path.join(root, "xml", "all")
        os.makedirs(xml_dir)
        with open(os.path.join(xml_dir, "Interactive Fiction.xml"), "w") as f:
            f.write(XML_TEMPLATE)
        img_dir = os.path.join(root, "Images", "Interactive Fiction", "Icon")
        os.makedirs(img_dir)
        with open(os.path.join(img_dir, "Test Game (1995).png"), "wb") as f:
            f.write(b"\x89PNG\r\n")

        lib = _build_library(root)
        game = _make_game(lib)
        assert game is not None
        assert game.image_paths.get("icon") == os.path.join(
            img_dir, "Test Game (1995).png"
        )

    def test_poster_fallback_as_cover_when_no_box_art(self, tmp_path):
        root = str(tmp_path)
        xml_dir = os.path.join(root, "xml", "all")
        os.makedirs(xml_dir)
        with open(os.path.join(xml_dir, "Interactive Fiction.xml"), "w") as f:
            f.write(XML_TEMPLATE)
        img_dir = os.path.join(root, "Images", "Interactive Fiction", "Poster")
        os.makedirs(img_dir)
        with open(os.path.join(img_dir, "Test Game (1995).png"), "wb") as f:
            f.write(b"\x89PNG\r\n")

        lib = _build_library(root)
        game = _make_game(lib)
        assert game is not None
        assert game.image_paths.get("box_front") is None
        assert game.primary_cover_path == os.path.join(
            img_dir, "Test Game (1995).png"
        )

    def test_box_front_takes_priority_over_poster(self, tmp_path):
        root = str(tmp_path)
        xml_dir = os.path.join(root, "xml", "all")
        os.makedirs(xml_dir)
        with open(os.path.join(xml_dir, "Interactive Fiction.xml"), "w") as f:
            f.write(XML_TEMPLATE)
        base = os.path.join(root, "Images", "Interactive Fiction")
        box_dir = os.path.join(base, "Box - Front")
        poster_dir = os.path.join(base, "Poster")
        os.makedirs(box_dir)
        os.makedirs(poster_dir)
        box_path = os.path.join(box_dir, "Test Game (1995).png")
        poster_path = os.path.join(poster_dir, "Test Game (1995).png")
        for p in (box_path, poster_path):
            with open(p, "wb") as f:
                f.write(b"\x89PNG\r\n")

        lib = _build_library(root)
        game = _make_game(lib)
        assert game is not None
        assert game.image_paths.get("poster") == poster_path
        assert game.primary_cover_path == box_path

    def test_poster_in_gallery_list(self, tmp_path):
        root = str(tmp_path)
        xml_dir = os.path.join(root, "xml", "all")
        os.makedirs(xml_dir)
        with open(os.path.join(xml_dir, "Interactive Fiction.xml"), "w") as f:
            f.write(XML_TEMPLATE)
        poster_dir = os.path.join(
            root, "Images", "Interactive Fiction", "Poster"
        )
        os.makedirs(poster_dir)
        poster_path = os.path.join(poster_dir, "Test Game (1995).png")
        with open(poster_path, "wb") as f:
            f.write(b"\x89PNG\r\n")

        lib = _build_library(root)
        game = _make_game(lib)
        assert game is not None
        gallery = game.image_paths.get("gallery", [])
        assert poster_path in gallery

    def test_empty_region_subdir_walks_without_error(self, tmp_path):
        root = str(tmp_path)
        xml_dir = os.path.join(root, "xml", "all")
        os.makedirs(xml_dir)
        with open(os.path.join(xml_dir, "Interactive Fiction.xml"), "w") as f:
            f.write(XML_TEMPLATE)
        base = os.path.join(root, "Images", "Interactive Fiction")
        for category in ("Poster", "Icon"):
            for region in ("North America", "United States", "World"):
                os.makedirs(os.path.join(base, category, region))

        lib = _build_library(root)
        game = _make_game(lib)
        assert game is not None
        assert game.image_paths.get("poster") is None
        assert game.image_paths.get("icon") is None
