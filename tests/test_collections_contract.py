"""Collection ABC contract tests — every collection implements every hook.

Regression guard for the dreamm_variants crash (window.py called
``cfg.dreamm_variants(...)`` on every active collection, but only eXoDREAMM
defined it; the base ``__getattr__`` proxy fell through to ProjectConfig and
raised AttributeError).  These tests call each hook on every registered
collection to ensure none raise AttributeError — i.e., every per-collection
hook either has a base-class stub or a concrete override.

Also pins the cross-collection stub contract: ``scummvm_variants`` and
``dreamm_variants`` return ``[]`` outside their owning collection, and
``can_native_launch`` / ``build_launch_argv`` are consistent with the
Launcher's dispatch (native path for True, launch_helper.sh fallback for
False).
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from core.collections import ALL_PROJECTS
from core.collections.base import Collection
from core.game_library import Game


def _game() -> Game:
    return Game(
        id="test",
        title="Test Game",
        sort_title="Test Game",
        app_path="eXo\\eXoDREAMM\\!DREAMM\\Test\\Test.bat",
        root_folder="eXo\\eXoDREAMM\\!DREAMM\\testgame",
        platform="DREAMM",
        genre="",
        developer="",
        publisher="",
        release_year=1995,
        rating="",
        community_rating=0.0,
        notes="",
        series="",
        play_mode="",
        max_players=1,
        source="",
        game_dir="testgame",
        gamename="testgame",
    )


def _root(tmp_path) -> str:
    """Minimal collection root so path helpers don't crash."""
    os.makedirs(os.path.join(tmp_path, "eXo"))
    return str(tmp_path)


# Hooks that must be callable on every collection, with their (param → value)
# mapping.  ``build_launch_argv`` is handled separately because non-native
# collections legitimately raise NotImplementedError (unreachable at runtime —
# the Launcher checks can_native_launch first).
_HOOKS: list[tuple[str, dict[str, Any]]] = [
    ("scummvm_variants", {"root": "root", "game": "game"}),
    ("dreamm_variants", {"root": "root", "game": "game"}),
    ("launch_cwd", {"root": "root"}),
    ("is_lite_file", {"parts": "parts"}),
    ("needs_content_setup", {"root": "root"}),
    ("default_xml_mode", {"root": "root", "show_mature": "show_mature"}),
]

_IDS = [c.config.id for c in ALL_PROJECTS]

# (collection_id, hook_name, param_name → arg_value) for every hook × collection.
_CASES: list[tuple[str, str, dict[str, Any]]] = [
    (col.config.id, name, params) for col in ALL_PROJECTS for name, params in _HOOKS
]
_CASE_IDS = [f"{pid}[{name}]" for pid, name, _ in _CASES]


class TestAbcContract:
    """Every collection implements every ABC hook without raising AttributeError."""

    @pytest.mark.parametrize("collection_id, hook_name, params", _CASES, ids=_CASE_IDS)
    def test_hook_resolves_on_every_collection(self, collection_id, hook_name, params,
                                               tmp_path):
        """The hook is callable on this collection (no AttributeError from the
        __getattr__ proxy falling through to ProjectConfig)."""
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        fn = getattr(col, hook_name)  # raises AttributeError if undefined
        assert callable(fn)

    @pytest.mark.parametrize("collection_id, hook_name, params", _CASES, ids=_CASE_IDS)
    def test_hook_callable_without_error(self, collection_id, hook_name, params,
                                         tmp_path):
        """Calling the hook with a valid stub returns a typed value (no raise)."""
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        root = _root(tmp_path)
        args = {
            "root": root,
            "game": _game(),
            "parts": ["Content", "x.zip"],
            "show_mature": False,
        }
        result = getattr(col, hook_name)(*[args[p] for p in params])

        expected_type = {
            "scummvm_variants": list,
            "dreamm_variants": list,
            "launch_cwd": str,
            "is_lite_file": bool,
            "needs_content_setup": bool,
            "default_xml_mode": str,
        }[hook_name]
        assert isinstance(result, expected_type), (
            f"{collection_id}.{hook_name} returned {type(result).__name__}, "
            f"expected {expected_type.__name__}"
        )

    @pytest.mark.parametrize("collection_id", _IDS)
    def test_build_launch_argv_native(self, collection_id, tmp_path):
        """Native collections return (argv, err) without raising."""
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        if col.can_native_launch:
            argv, err = col.build_launch_argv(_root(tmp_path), _game(), {})
            assert argv is None or isinstance(argv, list)
            assert isinstance(err, str)

    @pytest.mark.parametrize("collection_id", _IDS)
    def test_build_launch_argv_non_native_raises(self, collection_id):
        """Non-native collections raise NotImplementedError (unreachable at
        runtime — Launcher routes them to launch_helper.sh first)."""
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        if not col.can_native_launch:
            with pytest.raises(NotImplementedError):
                col.build_launch_argv("/nonexistent", _game(), {})


class TestVariantStubs:
    """Cross-collection stub contract: variant hooks return [] outside their
    owning collection."""

    @pytest.mark.parametrize("collection_id", _IDS)
    def test_scummvm_variants_empty_off_collection(self, collection_id, tmp_path):
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        if collection_id != "exoscummvm":
            assert col.scummvm_variants(_root(tmp_path), _game()) == []

    @pytest.mark.parametrize("collection_id", _IDS)
    def test_dreamm_variants_empty_off_collection(self, collection_id, tmp_path):
        """Regression: dreamm_variants must exist on every collection (base stub)
        and return [] outside eXoDREAMM."""
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        if collection_id != "exodreamm":
            assert col.dreamm_variants(_root(tmp_path), _game()) == []

    def test_scummvm_variants_defined_in_base(self):
        """scummvm_variants lives on the base class so it's available on every
        collection even if a subclass forgets to override it."""
        assert "scummvm_variants" in vars(Collection)

    def test_dreamm_variants_defined_in_base(self):
        """dreamm_variants must live on the base class (regression: it was only
        on eXoDREAMM, so the __getattr__ proxy raised AttributeError on every
        other collection when window.py called it)."""
        assert "dreamm_variants" in vars(Collection)


class TestCanNativeLaunchConsistency:
    """can_native_launch is a consistent bool; build_launch_argv is only
    required for native collections."""

    @pytest.mark.parametrize("collection_id", _IDS)
    def test_can_native_launch_is_bool(self, collection_id):
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        assert isinstance(col.can_native_launch, bool)

    @pytest.mark.parametrize("collection_id, expected", [
        ("exodos", True),
        ("exowin3x", True),
        ("exoscummvm", True),
        ("exodreamm", True),
        ("exoappleiigs", True),
        ("exoif", True),
        ("exowin9x", False),
    ])
    def test_can_native_launch_values(self, collection_id, expected):
        """Pins the native-launch matrix so a regression (e.g., a collection
        silently becoming non-native) is caught immediately."""
        from core.collections import get_project

        col = get_project(collection_id)
        assert col is not None
        assert col.can_native_launch is expected
