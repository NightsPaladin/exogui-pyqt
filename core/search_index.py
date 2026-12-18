"""
core/search_index.py — Inverted index for fast game search.

Builds an index of words → game_ids for title, genre, developer, publisher.
Search queries are tokenized and intersected for O(1) per-term lookup.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

_WORD_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


@dataclass
class SearchIndex:
    """Inverted index mapping normalized words to sets of game IDs."""
    _index: dict[str, set[str]] = field(default_factory=dict)
    _game_map: dict[str, str] = field(default_factory=dict)

    def add_game(self, game_id: str, title: str, genre: str,
                 developer: str, publisher: str) -> None:
        """Add a game to the index."""
        self._game_map[game_id] = game_id  # store id as key for now
        for text in (title, genre, developer, publisher):
            for word in _WORD_RE.findall(text.lower()):
                self._index.setdefault(word, set()).add(game_id)

    def search(self, query: str) -> list[str]:
        """Return game IDs matching *query* (case-insensitive, tokenized)."""
        terms = _WORD_RE.findall(query.lower())
        if not terms:
            return []
        # Start with the first term's set, intersect with others
        result: set[str] | None = None
        for term in terms:
            term_set = self._index.get(term)
            if term_set is None:
                return []
            if result is None:
                result = term_set.copy()
            else:
                result &= term_set
        return list(result) if result else []

    def clear(self) -> None:
        self._index.clear()
        self._game_map.clear()
