"""Gap 2: ManualPath parsing and resolution."""

from __future__ import annotations

import os

from core.game_library import GameLibrary
from core.project import _EXODOS_CONFIG

XML_WITH_MANUAL = """<?xml version="1.0" encoding="UTF-8"?>
<LaunchBox DataVersion="14.1">
  <Game>
    <ID>1</ID>
    <Title>BARQ</Title>
    <SortTitle>BARQ</SortTitle>
    <ApplicationPath>eXo\\eXoDOS\\!dos\\barq\\BARQ.bat</ApplicationPath>
    <RootFolder>eXo\\eXoDOS\\!dos\\barq</RootFolder>
    <Platform>MS-DOS</Platform>
    <Genre>Adventure</Genre>
    <ReleaseDate>1996-01-01</ReleaseDate>
    <ManualPath>Manuals\\MS-DOS\\BARQ - The Rise of Freedom (1996).TXT</ManualPath>
    <PlayMode>Single Player</PlayMode>
  </Game>
</LaunchBox>
"""

XML_NO_MANUAL = """<?xml version="1.0" encoding="UTF-8"?>
<LaunchBox DataVersion="14.1">
  <Game>
    <ID>2</ID>
    <Title>No Manual Game</Title>
    <SortTitle>No Manual Game</SortTitle>
    <ApplicationPath>eXo\\eXoDOS\\!dos\\nomani\\NoManual.bat</ApplicationPath>
    <RootFolder>eXo\\eXoDOS\\!dos\\nomani</RootFolder>
    <Platform>MS-DOS</Platform>
    <Genre>Puzzle</Genre>
    <ReleaseDate>1995-01-01</ReleaseDate>
    <PlayMode>Single Player</PlayMode>
  </Game>
</LaunchBox>
"""

XML_MISSING_MANUAL = """<?xml version="1.0" encoding="UTF-8"?>
<LaunchBox DataVersion="14.1">
  <Game>
    <ID>3</ID>
    <Title>Missing Manual</Title>
    <SortTitle>Missing Manual</SortTitle>
    <ApplicationPath>eXo\\eXoDOS\\!dos\\missman\\Missing.bat</ApplicationPath>
    <RootFolder>eXo\\eXoDOS\\!dos\\missman</RootFolder>
    <Platform>MS-DOS</Platform>
    <Genre>Adventure</Genre>
    <ReleaseDate>1994-01-01</ReleaseDate>
    <ManualPath>Manuals\\MS-DOS\\Missing Manual (1994).TXT</ManualPath>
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


class TestManualPathParsing:
    def test_manual_path_parsed_and_normalized(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_WITH_MANUAL)
        game = _game(lib, "BARQ")
        assert game is not None
        assert game.manual_path == "Manuals/MS-DOS/BARQ - The Rise of Freedom (1996).TXT"

    def test_manual_abs_path_resolved(self, tmp_path):
        root = str(tmp_path)
        manual = os.path.join(root, "Manuals", "MS-DOS", "BARQ - The Rise of Freedom (1996).TXT")
        os.makedirs(os.path.dirname(manual), exist_ok=True)
        with open(manual, "w") as f:
            f.write("manual content")
        lib = _build(root, XML_WITH_MANUAL)
        game = _game(lib, "BARQ")
        assert game is not None
        assert game.manual_abs_path == manual

    def test_missing_manual_file_clears_abs_path(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_MISSING_MANUAL)
        game = _game(lib, "Missing Manual")
        assert game is not None
        assert game.manual_path == "Manuals/MS-DOS/Missing Manual (1994).TXT"
        assert game.manual_abs_path == ""

    def test_no_manual_element(self, tmp_path):
        root = str(tmp_path)
        lib = _build(root, XML_NO_MANUAL)
        game = _game(lib, "No Manual Game")
        assert game is not None
        assert game.manual_path == ""
        assert game.manual_abs_path == ""
