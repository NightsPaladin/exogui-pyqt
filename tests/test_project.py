"""Tests for core.project — ProjectConfig methods, detect_project, get_project, ALL_PROJECTS."""

from __future__ import annotations

import os

import pytest

from core.project import (
    ALL_PROJECTS,
    EXOAPPLEIIGS,
    EXODOS,
    EXODREAMM,
    EXOIF,
    EXOSCUMMVM,
    EXOWIN3X,
    EXOWIN9X,
    ProjectConfig,
    detect_project,
    get_project,
)


class TestProjectConfigPaths:
    """Tests for ProjectConfig path helper methods."""

    def test_xml_path_auto(self):
        path = EXODOS.xml_path("/collection", "auto")
        assert path == "/collection/Data/Platforms/MS-DOS.xml"

    def test_xml_path_all(self):
        path = EXODOS.xml_path("/collection", "all")
        assert path == "/collection/xml/all/MS-DOS.xml"

    def test_xml_path_family(self):
        path = EXODOS.xml_path("/collection", "family")
        assert path == "/collection/xml/family/MS-DOS.xml"

    def test_xml_path_kidsafe(self):
        path = EXODOS.xml_path("/collection", "kidsafe")
        assert path == "/collection/xml/kidsafe/MS-DOS.xml"

    def test_xml_path_unknown_mode_falls_back_to_auto(self):
        path = EXODOS.xml_path("/collection", "nonexistent")
        assert path == "/collection/Data/Platforms/MS-DOS.xml"

    def test_abs_image_base(self):
        path = EXODOS.abs_image_base("/collection")
        assert path == "/collection/Images/MS-DOS"

    def test_abs_music_base(self):
        path = EXODOS.abs_music_base("/collection")
        assert path == "/collection/Music/MS-DOS"

    def test_abs_music_base_empty(self):
        path = EXOAPPLEIIGS.abs_music_base("/collection")
        assert path == "/collection/Music/Apple IIGS"

    def test_abs_video_base(self):
        path = EXODOS.abs_video_base("/collection")
        assert path == "/collection/Videos/MS-DOS"

    def test_abs_video_base_empty(self):
        # EXOAPPLEIIGS has video_subdir=""
        path = EXOAPPLEIIGS.abs_video_base("/collection")
        assert path == ""

    def test_abs_game_data(self):
        path = EXODOS.abs_game_data("/collection")
        assert path == "/collection/eXo/eXoDOS"

    def test_abs_scripts(self):
        path = EXODOS.abs_scripts("/collection")
        assert path == "/collection/eXo/eXoDOS/!dos"

    def test_aria_index_path(self):
        path = EXODOS.aria_index_path("/collection")
        assert path == "/collection/eXo/util/aria/index.txt"

    def test_torrent_path(self):
        path = EXODOS.torrent_path("/collection")
        assert path == "/collection/eXo/util/aria/eXoDOS.torrent"

    def test_torrent_path_empty(self):
        # Create a config with no torrent_name
        config = ProjectConfig(
            id="custom",
            display_name="Custom",
            platform_tag="Custom",
            xml_variants={"auto": "xml/custom.xml"},
            image_subdir="Images/Custom",
            music_subdir="",
            video_subdir="",
            game_data_subdir="eXo/Custom",
            scripts_subdir="eXo/Custom/!custom",
            default_emulator="custom",
            detect_marker="eXo/Custom",
        )
        path = config.torrent_path("/collection")
        assert path == ""


class TestProjectConfigFields:
    """Tests for ProjectConfig field values."""

    def test_exodos_fields(self):
        assert EXODOS.id == "exodos"
        assert EXODOS.display_name == "eXoDOS"
        assert EXODOS.platform_tag == "MS-DOS"
        assert EXODOS.default_emulator == "dosbox-staging"
        assert EXODOS.detect_marker == "eXo/eXoDOS"
        assert EXODOS.torrent_name == "eXoDOS.torrent"
        assert EXODOS.gamedata_content_subdir == "Content/GameData/eXoDOS"

    def test_exowin3x_fields(self):
        assert EXOWIN3X.id == "exowin3x"
        assert EXOWIN3X.display_name == "eXoWin3x"
        assert EXOWIN3X.platform_tag == "Windows 3x"
        assert EXOWIN3X.default_emulator == "dosbox-staging"

    def test_exoscummvm_fields(self):
        assert EXOSCUMMVM.id == "exoscummvm"
        assert EXOSCUMMVM.display_name == "eXoScummVM"
        assert EXOSCUMMVM.platform_tag == "ScummVM"
        assert EXOSCUMMVM.video_subdir == ""

    def test_exowin9x_fields(self):
        assert EXOWIN9X.id == "exowin9x"
        assert EXOWIN9X.display_name == "eXoWin9x"
        assert EXOWIN9X.platform_tag == "Windows 9x"
        assert EXOWIN9X.default_emulator == "wine"

    def test_exoappleiigs_fields(self):
        assert EXOAPPLEIIGS.id == "exoappleiigs"
        assert EXOAPPLEIIGS.display_name == "eXoAppleIIGS"
        assert EXOAPPLEIIGS.platform_tag == "Apple IIGS"
        assert EXOAPPLEIIGS.video_subdir == ""

    def test_exodreamm_fields(self):
        assert EXODREAMM.id == "exodreamm"
        assert EXODREAMM.display_name == "eXoDREAMM"
        assert EXODREAMM.platform_tag == "DREAMM"

    def test_exoif_fields(self):
        assert EXOIF.id == "exoif"
        assert EXOIF.display_name == "eXoIF"
        assert EXOIF.platform_tag == "Interactive Fiction"
        assert EXOIF.default_emulator == "frotz"
        assert EXOIF.torrent_name == "eXoIF.torrent"


class TestDetectProject:
    """Tests for detect_project()."""

    def test_detect_exodos(self, tmp_project):
        config = detect_project(str(tmp_project))
        assert config is EXODOS

    def test_detect_project_returns_none_for_empty_dir(self, tmp_path):
        config = detect_project(str(tmp_path))
        assert config is None

    def test_detect_project_returns_first_match(self, tmp_path):
        # Create both markers — should return the first in ALL_PROJECTS order
        (tmp_path / "eXo" / "eXoDOS").mkdir(parents=True)
        (tmp_path / "eXo" / "eXoWin3x").mkdir(parents=True)
        config = detect_project(str(tmp_path))
        assert config is EXODOS


class TestGetProject:
    """Tests for get_project()."""

    def test_get_exodos(self):
        assert get_project("exodos") is EXODOS

    def test_get_exowin3x(self):
        assert get_project("exowin3x") is EXOWIN3X

    def test_get_exoscummvm(self):
        assert get_project("exoscummvm") is EXOSCUMMVM

    def test_get_exowin9x(self):
        assert get_project("exowin9x") is EXOWIN9X

    def test_get_exoappleiigs(self):
        assert get_project("exoappleiigs") is EXOAPPLEIIGS

    def test_get_exodreamm(self):
        assert get_project("exodreamm") is EXODREAMM

    def test_get_exoif(self):
        assert get_project("exoif") is EXOIF

    def test_get_unknown(self):
        assert get_project("nonexistent") is None


class TestAllProjects:
    """Tests for ALL_PROJECTS list completeness."""

    def test_all_projects_count(self):
        assert len(ALL_PROJECTS) == 7

    def test_all_projects_unique_ids(self):
        ids = [p.id for p in ALL_PROJECTS]
        assert len(ids) == len(set(ids))

    def test_all_projects_ids_match_get_project(self):
        for config in ALL_PROJECTS:
            assert get_project(config.id) is config

    def test_all_projects_have_required_fields(self):
        for config in ALL_PROJECTS:
            assert config.id
            assert config.display_name
            assert config.platform_tag
            assert config.xml_variants
            assert "auto" in config.xml_variants
            assert config.image_subdir
            assert config.game_data_subdir
            assert config.scripts_subdir
            assert config.default_emulator
            assert config.detect_marker
