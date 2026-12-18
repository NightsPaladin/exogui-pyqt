"""Gap 3: WikipediaURL and ReleaseType parsing."""

from __future__ import annotations

import os

from core.game_library import GameLibrary
from core.project import _EXODOS_CONFIG

XML_WITH_WIKI_AND_RELEASE = """<?xml version="1.0" encoding="UTF-8"?>
<LaunchBox DataVersion="14.1">
  <Game>
    <ID>1</ID>
    <Title>Test Game</Title>
    <SortTitle>Test Game</SortTitle>
    <ApplicationPath>eXo\\eXoDOS\\!dos\\testgame\\Test.bat</ApplicationPath>
    <RootFolder>eXo\\eXoDOS\\!dos\\testgame</RootFolder>
    <Platform>MS-DOS</Platform>
    <Genre>Adventure</Genre>
    <ReleaseDate>1995-01-01</ReleaseDate>
    <WikipediaURL>https://en.wikipedia.org/wiki/Test_Game</WikipediaURL>
    <ReleaseType>Demo</ReleaseType>
    <PlayMode>Single Player</PlayMode>
  </Game>
</LaunchBox>
"""

XML_WITHOUT_WIKI = """<?xml version="1.0" encoding="UTF-8"?>
<LaunchBox DataVersion="14.1">
  <Game>
    <ID>2</ID>
    <Title>No Wiki Game</Title>
    <SortTitle>No Wiki Game</SortTitle>
    <ApplicationPath>eXo\\eXoDOS\\!dos\\nowiki\\NoWiki.bat</ApplicationPath>
    <RootFolder>eXo\\eXoDOS\\!dos\\nowiki</RootFolder>
    <Platform>MS-DOS</Platform>
    <Genre>Puzzle</Genre>
    <ReleaseDate>1994-01-01</ReleaseDate>
    <PlayMode>Single Player</PlayMode>
  </Game>
</LaunchBox>
"""


def _build(root: str, xml_content: str) -> GameLibrary:
    xml_dir = os.path.join(root, "Data", "Platforms")
    os.makedirs(xml_dir, exist_ok=True)
    with open(os.path.join(xml_dir, "MS-DOS.xml"), "w") as f:
        f.write(xml_content)
    lib = GameLibrary(root, xml_mode="auto", config=_EXODOS_CONFIG)
    lib.load(force_reload=True)
    return lib


def _game(lib: GameLibrary, title: str):
    for g in lib.games:
        if g.title == title:
            return g
    return None


class TestWikipediaUrl:
    def test_wikipedia_url_parsed(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_WITH_WIKI_AND_RELEASE)
        game = _game(lib, "Test Game")
        assert game is not None
        assert game.wikipedia_url == "https://en.wikipedia.org/wiki/Test_Game"

    def test_wikipedia_url_empty_when_absent(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_WITHOUT_WIKI)
        game = _game(lib, "No Wiki Game")
        assert game is not None
        assert game.wikipedia_url == ""


class TestReleaseType:
    def test_release_type_parsed(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_WITH_WIKI_AND_RELEASE)
        game = _game(lib, "Test Game")
        assert game is not None
        assert game.release_type == "Demo"

    def test_release_type_empty_when_absent(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_WITHOUT_WIKI)
        game = _game(lib, "No Wiki Game")
        assert game is not None
        assert game.release_type == ""
