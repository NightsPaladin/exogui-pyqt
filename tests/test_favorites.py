"""Tests for core.favorites — FavoritesStore."""

from __future__ import annotations

import pytest

from core.favorites import FavoritesStore


class TestFavoritesStore:
    """Tests for FavoritesStore methods."""

    def test_is_favorite_new_store(self):
        store = FavoritesStore()
        assert store.is_favorite("exodos", "game1") is False

    def test_is_favorite_with_data(self):
        store = FavoritesStore({"exodos": ["game1", "game2"]})
        assert store.is_favorite("exodos", "game1") is True
        assert store.is_favorite("exodos", "game2") is True
        assert store.is_favorite("exodos", "game3") is False

    def test_is_favorite_wrong_project(self):
        store = FavoritesStore({"exodos": ["game1"]})
        assert store.is_favorite("exowin3x", "game1") is False

    def test_is_favorite_empty_game_id(self):
        store = FavoritesStore({"exodos": ["game1"]})
        assert store.is_favorite("exodos", "") is False

    def test_is_favorite_none_game_id(self):
        store = FavoritesStore({"exodos": ["game1"]})
        assert store.is_favorite("exodos", "") is False

    def test_toggle_adds_favorite(self):
        store = FavoritesStore()
        result = store.toggle("exodos", "game1")
        assert result is True
        assert store.is_favorite("exodos", "game1") is True

    def test_toggle_removes_favorite(self):
        store = FavoritesStore({"exodos": ["game1"]})
        result = store.toggle("exodos", "game1")
        assert result is False
        assert store.is_favorite("exodos", "game1") is False

    def test_toggle_returns_correct_boolean(self):
        store = FavoritesStore()
        # Adding should return True
        assert store.toggle("exodos", "game1") is True
        # Removing should return False
        assert store.toggle("exodos", "game1") is False
        # Adding again should return True
        assert store.toggle("exodos", "game1") is True

    def test_toggle_empty_game_id(self):
        store = FavoritesStore()
        result = store.toggle("exodos", "")
        assert result is False

    def test_toggle_none_game_id(self):
        store = FavoritesStore()
        result = store.toggle("exodos", "")
        assert result is False

    def test_get_set(self):
        store = FavoritesStore({"exodos": ["game1", "game2"]})
        s = store.get_set("exodos")
        assert s == {"game1", "game2"}

    def test_get_set_empty_project(self):
        store = FavoritesStore()
        s = store.get_set("nonexistent")
        assert s == set()

    def test_get_set_returns_copy(self):
        store = FavoritesStore({"exodos": ["game1"]})
        s1 = store.get_set("exodos")
        s1.add("game2")
        # Modifying the returned set should not affect the store
        s2 = store.get_set("exodos")
        assert s2 == {"game1"}

    def test_to_dict(self):
        store = FavoritesStore({"exodos": ["game1", "game2"]})
        d = store.to_dict()
        assert d == {"exodos": ["game1", "game2"]}

    def test_to_dict_empty(self):
        store = FavoritesStore()
        d = store.to_dict()
        assert d == {}

    def test_to_dict_returns_list_not_set(self):
        store = FavoritesStore({"exodos": ["game1"]})
        d = store.to_dict()
        assert isinstance(d["exodos"], list)

    def test_init_with_invalid_data(self):
        store = FavoritesStore({"exodos": ["game1", 42, None, "game2"]})
        assert store.is_favorite("exodos", "game1") is True
        assert store.is_favorite("exodos", "game2") is True
        # Non-string values should be filtered out

    def test_init_with_none_data(self):
        store = FavoritesStore(None)
        assert store.to_dict() == {}

    def test_init_with_empty_dict(self):
        store = FavoritesStore({})
        assert store.to_dict() == {}

    def test_toggle_multiple_games(self):
        store = FavoritesStore()
        store.toggle("exodos", "game1")
        store.toggle("exodos", "game2")
        store.toggle("exowin3x", "game3")
        d = store.to_dict()
        assert "exodos" in d
        assert "exowin3x" in d
        assert len(d["exodos"]) == 2
        assert len(d["exowin3x"]) == 1
