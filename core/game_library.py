"""
game_library.py — Parse a LaunchBox XML catalogue and build the game list.

Supports multiple eXo collection types via ProjectConfig (see core/project.py).
Resolves:
  - Game metadata from the collection's XML file
  - Emulator per game from eXo/util/dosbox_macos.txt or dosbox_linux.txt
  - Sanitization-aware image, music, and video matches from the collection media directories
  - Installed status (game data directory exists in game_data_subdir)
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import pickle
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING

from core import aria_index as _aria_index
from core.debug import dbg
from core.project import ProjectConfig
from core.search_index import SearchIndex

if TYPE_CHECKING:  # base imports game_library; runtime import would be circular
    from core.collections.base import Collection


class LoadAbortedError(Exception):
    """Raised from GameLibrary.load() when should_stop() turns true (app quit)."""

# ── pre-compiled patterns (avoid per-call re-cache lookups) ──────────────────

_RE_LEADING_ELLIPSIS_ARTICLE = re.compile(
    r"^(?:\.{3}|…)\s*(?:The|A|An)\s+", re.IGNORECASE
)
_RE_AMP = re.compile(r"\s*&\s*")
_RE_WORD_NUMS = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\b", re.IGNORECASE
)
_WORD_TO_NUM: dict[str, str] = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
}
# Roman numerals: longest alternatives first to avoid partial matches
_RE_ROMAN_NUMS = re.compile(
    r"\b(viii|vii|iii|ix|vi|iv|ii|x|v|i)\b", re.IGNORECASE
)
_ROMAN_TO_NUM: dict[str, str] = {
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5",
    "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
}
_RE_COLON       = re.compile(r"\s*:\s*")
_RE_DASH        = re.compile(r"\s+-\s+")
_RE_MULTI_SPACE = re.compile(r"\s+")
_RE_NON_ALNUM   = re.compile(r"[^0-9a-z]+")
_RE_TRAILING_ARTICLE = re.compile(r"^(?P<body>.+), (?P<article>The|A|An)$", re.IGNORECASE)
_RE_LEADING_ARTICLE  = re.compile(r"^(?P<article>The|A|An) (?P<body>.+)$",  re.IGNORECASE)
_RE_YEAR_SUFFIX = re.compile(r"\s*\(\d{4}\)\s*$")
_RE_RELEASE_YEAR = re.compile(r"(\d{4})")
_RE_INSTALL_YEAR_SCRIPT = re.compile(r"\(\d{4}\)\.(bsh|msh|command|sh)$")

# Exception.bsh variant-menu parsing
_RE_VARIANT_ECHO    = re.compile(
    r'echo\s+"Press\s+(\d+)\s+(?:to\s+play\s+[^"]+?using\s+|for\s+|to\s+)(.*?)"',
    re.IGNORECASE,
)
_RE_VARIANT_GOTO    = re.compile(
    r'\[\s*\$errorlevel\s*==\s*[\'"](\d+)[\'"]\s*\]\s*&&\s*goto\s+(\w+)',
    re.IGNORECASE,
)
_RE_VARIANT_LABEL   = re.compile(r'^:\s*(\w+)\s*$', re.MULTILINE)
_RE_VARIANT_DOSBOX  = re.compile(r'eval\s+".*?\$[{(]?[Dd][Oo][Ss][Bb][Oo][Xx]', re.IGNORECASE)
_RE_VARIANT_SCUMMVM = re.compile(r'flatpak\s+run\s+com\.retro_exo\.scummvm', re.IGNORECASE)
_RE_VARIANT_CONF    = re.compile(r'/(dosbox[^"\'\\/ ]*\.conf)(?:["\' \\]|$)', re.IGNORECASE)
_RE_VARIANT_SCUMMVM_PATH = re.compile(r'-p\./([^\s]+)')
_RE_LINUX_CONF      = re.compile(r'_linux(\.conf)$', re.IGNORECASE)


# ── helpers ──────────────────────────────────────────────────────────────────

def _text(element: ET.Element, tag: str, default: str = "") -> str:
    node = element.find(tag)
    if node is not None and node.text:
        return node.text.strip()
    return default


def _iter_text_lines(path: str, *, encoding: str = "utf-8", errors: str = "replace") -> list[str]:
    """Return text lines from an optional collection file, or ``[]`` on I/O failure."""
    try:
        with open(path, encoding=encoding, errors=errors) as fh:
            return fh.readlines()
    except OSError:
        return []


def _safe_mtime_token(path: str) -> str:
    """Return the path mtime as a cache-key token, or ``"0"`` when unreadable."""
    try:
        return f"{os.path.getmtime(path):.0f}"
    except OSError:
        return "0"


_NAME_YEAR_RE = re.compile(r"^(?P<title>.+?)(?: )?\((?P<year>\d{4}|[12]\d{2}x)\)$")


def _launch_stem_from_path(rel_path: str) -> str:
    cleaned = rel_path.replace("\\", "/").strip()
    if not cleaned:
        return ""
    return os.path.splitext(os.path.basename(cleaned))[0].strip()


@lru_cache(maxsize=65536)
def _strip_name_year(value: str) -> str:
    match = _NAME_YEAR_RE.fullmatch(value.strip())
    if match is not None:
        return match.group("title").strip()
    return value.strip()


def _unique_nonempty(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        cleaned = value.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(cleaned)
    return ordered


def _normalize_article_segment(segment: str) -> str:
    """Canonicalize a single title segment's leading/trailing article."""
    segment = segment.strip()
    m = _RE_TRAILING_ARTICLE.fullmatch(segment)
    if m:
        return f"{m.group('body')}, {m.group('article').title()}"
    m = _RE_LEADING_ARTICLE.fullmatch(segment)
    if m:
        return f"{m.group('body')}, {m.group('article').title()}"
    return segment


# NOTE: maxsize=262144 per function. Each entry stores a ~100-byte string.
# Total ~78MB worst case across all three functions. Acceptable for typical
# collections (<10k games). Re-evaluate if memory usage becomes an issue.
@lru_cache(maxsize=262144)
def _normalize_media_common(value: str) -> str:
    """
    Shared normalization steps (steps 1-6) for both key and skeleton functions.
    Handles ellipsis-articles, punctuation cleanup, word/roman numeral → digit.
    """
    normalized = _RE_LEADING_ELLIPSIS_ARTICLE.sub("", value.strip())
    normalized = normalized.replace("...", "").replace("…", "").replace("_", " ")
    normalized = _RE_AMP.sub(" and ", normalized)
    normalized = _RE_WORD_NUMS.sub(lambda m: _WORD_TO_NUM[m.group(0).lower()], normalized)
    normalized = _RE_ROMAN_NUMS.sub(lambda m: _ROMAN_TO_NUM[m.group(0).lower()], normalized)
    return normalized


@lru_cache(maxsize=262144)
def _normalize_media_match_key(value: str) -> str:
    normalized = _normalize_media_common(value)
    normalized = _RE_COLON.sub(" - ", normalized)
    normalized = _RE_DASH.sub(" - ", normalized)
    normalized = _RE_MULTI_SPACE.sub(" ", normalized)
    normalized = " - ".join(_normalize_article_segment(p) for p in normalized.split(" - "))
    return normalized.casefold()


@lru_cache(maxsize=262144)
def _normalize_media_match_skeleton(value: str) -> str:
    normalized = _normalize_media_common(value)
    normalized = _RE_COLON.sub(" ", normalized)
    normalized = _RE_DASH.sub(" ", normalized)
    normalized = _RE_MULTI_SPACE.sub(" ", normalized)
    return _RE_NON_ALNUM.sub("", normalized.casefold())


IMAGE_TYPES = {
    "box_front": "Box - Front",
    "box_front_reconstructed": "Box - Front - Reconstructed",
    "fanart_box_front": "Fanart - Box - Front",
    "box_3d": "Box - 3D",
    "box_full": "Box - Full",
    "box_back": "Box - Back",
    "box_back_reconstructed": "Box - Back - Reconstructed",
    "box_spine": "Box - Spine",
    "cart_front": "Cart - Front",
    "cart_back": "Cart - Back",
    "cart_3d": "Cart - 3D",
    "disc": "Disc",
    "advertisement_flyer_front": "Advertisement Flyer - Front",
    "advertisement_flyer_back": "Advertisement Flyer - Back",
    "banner": "Banner",
    "clear_logo": "Clear Logo",
    "background": "Fanart - Background",
    "fanart_disc": "Fanart - Disc",
    "fanart_box_back": "Fanart - Box - Back",
    "fanart_cart_front": "Fanart - Cart - Front",
    "fanart_cart_back": "Fanart - Cart - Back",
    "screenshot": "Screenshot - Gameplay",
    "screenshot_game_title": "Screenshot - Game Title",
    "screenshot_game_select": "Screenshot - Game Select",
    "screenshot_high_scores": "Screenshot - High Scores",
    "screenshot_game_over": "Screenshot - Game Over",
    "amazon_background": "Amazon Background",
    "amazon_poster": "Amazon Poster",
    "amazon_screenshot": "Amazon Screenshot",
    "epic_games_background": "Epic Games Background",
    "epic_games_poster": "Epic Games Poster",
    "epic_games_screenshot": "Epic Games Screenshot",
    "gog_poster": "GOG Poster",
    "gog_screenshot": "GOG Screenshot",
    "origin_background": "Origin Background",
    "origin_poster": "Origin Poster",
    "origin_screenshot": "Origin Screenshot",
    "steam_banner": "Steam Banner",
    "steam_poster": "Steam Poster",
    "steam_screenshot": "Steam Screenshot",
    "uplay_background": "Uplay Background",
    "uplay_thumbnail": "Uplay Thumbnail",
    "arcade_cabinet": "Arcade - Cabinet",
    "arcade_control_panel": "Arcade - Control Panel",
    "arcade_controls_information": "Arcade - Controls Information",
    "arcade_marquee": "Arcade - Marquee",
    "arcade_circuit_board": "Arcade - Circuit Board",
    "icon": "Icon",
    "poster": "Poster",
}

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif")

_IMAGE_INDEX_LIMIT = 20
_SINGLE_IMAGE_INDEXES = tuple(f"{idx:02d}" for idx in range(_IMAGE_INDEX_LIMIT + 1))
_SCREENSHOT_INDEXES = tuple(f"{idx:02d}" for idx in range(_IMAGE_INDEX_LIMIT + 1))
_COVER_IMAGE_TYPES = (
    "box_front",
    "box_front_reconstructed",
    "fanart_box_front",
    "box_3d",
    "box_full",
    "cart_front",
    "cart_3d",
    "disc",
    "advertisement_flyer_front",
    "steam_poster",
    "gog_poster",
    "epic_games_poster",
    "origin_poster",
    "amazon_poster",
    "uplay_thumbnail",
    "box_back",
    "box_back_reconstructed",
    "cart_back",
    "box_spine",
    "banner",
    "clear_logo",
    "fanart_disc",
    "fanart_box_back",
    "fanart_cart_front",
    "fanart_cart_back",
    "steam_banner",
    "amazon_background",
    "origin_background",
    "epic_games_background",
    "uplay_background",
    "background",
    "arcade_cabinet",
    "arcade_marquee",
    "arcade_control_panel",
    "arcade_controls_information",
    "arcade_circuit_board",
    "poster",
    "icon",
)
_SCREENSHOT_IMAGE_TYPES = (
    "screenshot",
    "screenshot_game_title",
    "screenshot_game_select",
    "screenshot_high_scores",
    "screenshot_game_over",
    "steam_screenshot",
    "gog_screenshot",
    "epic_games_screenshot",
    "origin_screenshot",
    "amazon_screenshot",
)
_DETAIL_GALLERY_IMAGE_TYPES = tuple(dict.fromkeys(
    _SCREENSHOT_IMAGE_TYPES
    + _COVER_IMAGE_TYPES
    + tuple(
        key for key in IMAGE_TYPES
        if key not in _SCREENSHOT_IMAGE_TYPES and key not in _COVER_IMAGE_TYPES
    )
))

_IS_LINUX   = sys.platform.startswith("linux")
_IS_WINDOWS = sys.platform == "win32"

# ── emulator display map ──────────────────────────────────────────────────────
# Path to the plain-text mapping file that lives alongside this package.
_APP_DIR              = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_EMU_DISPLAY_MAP_PATH = os.path.join(_APP_DIR, "emulator_display_map.txt")
_MACOS_MAP_PATH       = os.path.join(_APP_DIR, "emulator_macos_map.txt")

# ── disk cache ────────────────────────────────────────────────────────────────
# Bump _CACHE_VERSION whenever the Game dataclass or resolution logic changes
# in a way that makes old cache files incompatible.
# Cache lives inside the app directory so nothing is written to ~/.cache.
_CACHE_VERSION = 13
_CACHE_BASE    = os.path.join(_APP_DIR, ".cache", "library")


@lru_cache(maxsize=1)
def _load_macos_emu_map() -> dict[str, str]:
    """Load emulator_macos_map.txt into a {linux/win_cmd: macos_name} dict."""
    result: dict[str, str] = {}
    for line in _iter_text_lines(_MACOS_MAP_PATH):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, val = stripped.partition("=")
        key, val = key.strip(), val.strip()
        if key and val:
            result[key] = val
    return result


def _map_linux_cmd_to_macos(cmd: str) -> str:
    """Translate a Linux/Windows emulator command to its macOS name, or '' if unavailable."""
    mapped = _load_macos_emu_map().get(cmd)
    if not mapped or mapped == "unavailable":
        return ""
    return mapped


@lru_cache(maxsize=1)
def _load_emu_display_map() -> dict[str, str]:
    """
    Load emulator_display_map.txt into a {raw_command: display_name} dict.

    The file format is:  raw_command = display_name
    Lines starting with # and blank lines are ignored.
    The map is cached in memory after the first load.
    """
    result: dict[str, str] = {}
    for line in _iter_text_lines(_EMU_DISPLAY_MAP_PATH):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" in stripped:
            raw, _, display = stripped.partition("=")
            result[raw.strip()] = display.strip()
    return result


def emulator_display_name(raw: str | None) -> str:
    """
    Return a short human-readable emulator label for *raw*.

    Looks up *raw* in emulator_display_map.txt first.  Falls back to
    extracting the app-id from flatpak commands, or returns the raw string
    for macOS bare commands and unknown Windows paths.
    """
    if not raw:
        return ""
    emu_map = _load_emu_display_map()
    if raw in emu_map:
        return emu_map[raw]
    # Fallback for flatpak commands not yet in the map: return the app-id
    if "flatpak" in raw:
        m = re.search(r"com\.retro_exo\.([^\s]+)", raw)
        if m:
            return m.group(1)
    # Fallback for macOS bare commands, Windows paths, or any unknown format
    return raw


# ── data model ───────────────────────────────────────────────────────────────

@dataclass
class LaunchVariant:
    """One launch option parsed from an exception.bsh / exception.msh file."""
    label: str              # human-readable from echo line e.g. "DOSBox (EGA)"
    engine: str             # "dosbox" | "scummvm"
    conf: str = ""          # DOSBox: macOS conf filename override e.g. "dosboxH.conf"
    scummvm_id: str = ""    # ScummVM: game id e.g. "mortevielle"
    scummvm_path: str = ""  # ScummVM: path relative to collection eXo/ dir
    extra_args: list = field(default_factory=list)  # e.g. ["--language=en"]


@dataclass
class Extra:
    """A single file from the game's Extras/ folder."""
    name: str          # display name (filename without extension)
    path: str          # absolute path
    kind: str          # 'video' | 'pdf' | 'document' | 'audio' | 'image' | 'other'
    ext: str           # lowercase extension without dot


EXTRA_KINDS: dict[str, str] = {
    "mp4": "video", "avi": "video", "mkv": "video", "mov": "video",
    "mp3": "audio", "flac": "audio", "wav": "audio", "ogg": "audio",
    "pdf": "pdf",
    "txt": "document", "htm": "document", "html": "document",
    "doc": "document", "docx": "document", "rtf": "document",
    "jpg": "image", "jpeg": "image", "png": "image", "gif": "image",
    "cbr": "document", "cbz": "document",
}

# Files in Extras/ that are launcher scripts, not content
_EXTRA_SKIP_EXTS = {".bat", ".bsh", ".command", ".exe", ".sh"}
_COLLECTION_MUSIC_EXTENSIONS = (
    ".amf", ".dsm", ".m3u", ".mo3", ".mod", ".mp2", ".mp3",
    ".ogg", ".psm", ".s3m", ".sfx", ".voc", ".wav", ".xm",
)
_COLLECTION_VIDEO_EXTENSIONS = (".mp4", ".avi", ".mkv", ".mov")


@dataclass
class StemLookupIndex:
    exact: dict[str, list[str]] = field(default_factory=dict)
    normalized: dict[str, list[str]] = field(default_factory=dict)
    skeleton: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class CandidateStemGroup:
    exact: tuple[str, ...]
    normalized: tuple[str, ...]
    skeleton: tuple[str, ...]


@dataclass
class Game:
    id: str
    title: str
    sort_title: str
    app_path: str           # Windows-style relative path e.g. eXo\eXoDOS\!dos\<dir>\<name>.bat
    root_folder: str        # Windows-style e.g. eXo\eXoDOS\!dos\<dir>
    platform: str
    genre: str
    developer: str
    publisher: str
    release_year: int       # 0 if unknown
    rating: str
    community_rating: float
    notes: str
    series: str
    play_mode: str
    max_players: int
    source: str
    # resolved at library load time
    game_dir: str = ""          # short folder name, e.g. "$100000P"
    gamename: str = ""          # launch-script stem, e.g. "Dune 2 - … (1992)"
    emulator: str | None = ""   # raw emulator command (platform-specific); None when not in any map
    installed: bool = False
    zip_present: bool = True    # False when ZIP is absent (Lite mode)
    download_size_str: str = "" # non-empty when zip_present=False and game is in torrent index
    launch_stem: str = ""       # XML ApplicationPath basename without extension
    image_paths: dict = field(default_factory=dict)   # type→abs_path
    compat_note: str = ""       # non-empty → game runs but with degraded macOS support
    no_emulator_note: str = ""  # non-empty → no runnable emulator on this host; do not offer download/play
    extras: list = field(default_factory=list)        # list[Extra]
    launch_variants: list = field(default_factory=list)  # list[LaunchVariant]
    manual_path: str = ""       # raw XML <ManualPath>, backslash-normalized
    manual_abs_path: str = ""   # absolute path when the file exists on disk
    wikipedia_url: str = ""     # raw XML <WikipediaURL>
    release_type: str = ""      # raw XML <ReleaseType> e.g. "Retail", "Demo"

    @property
    def emulator_display(self) -> str:
        """Short human-readable emulator label suitable for the UI."""
        return emulator_display_name(self.emulator)

    @property
    def display_year(self) -> str:
        return str(self.release_year) if self.release_year else "Unknown"

    @property
    def genres(self) -> list[str]:
        return [g.strip() for g in self.genre.split(";") if g.strip()]

    @property
    def first_genre(self) -> str:
        return self.genres[0] if self.genres else ""

    @property
    def primary_cover_path(self) -> str:
        cover = self.image_paths.get("cover")
        if isinstance(cover, str):
            return cover
        box_front = self.image_paths.get("box_front")
        if isinstance(box_front, str):
            return box_front
        shots = self.image_paths.get("screenshots")
        if isinstance(shots, list) and shots:
            first = shots[0]
            if isinstance(first, str):
                return first
        return ""


# ── exception.bsh variant parsing ────────────────────────────────────────────

def _parse_exception_variants(content: str) -> list:
    """
    Parse an exception.bsh file and return a list[LaunchVariant].

    Returns [] if there is no interactive menu (wine-helper games, etc.).
    Returns a single-item list when the script is a direct launch (no menu)
    but invokes ScummVM — so the native launcher can use the correct path+id.
    Returns a multi-item list when there is a menu with multiple choices.
    """
    # ── find the boundary before label sections start ─────────────────────────
    # Only parse echo+goto from the preamble (before `: label` lines) so that
    # nested sub-menus inside label sections don't pollute the top-level menu.
    first_label_m = _RE_VARIANT_LABEL.search(content)
    preamble = content[:first_label_m.start()] if first_label_m else content

    # ── collect echo "Press N ..." entries in file order ─────────────────────
    echo_entries: list[tuple[str, str]] = []  # (key, description)
    for m in _RE_VARIANT_ECHO.finditer(preamble):
        key, desc = m.group(1), m.group(2).strip()
        echo_entries.append((key, desc))

    # ── collect errorlevel→goto mappings ─────────────────────────────────────
    goto_map: dict[str, str] = {}  # key → label name
    for m in _RE_VARIANT_GOTO.finditer(preamble):
        key, label = m.group(1), m.group(2).lower()
        goto_map[key] = label

    # ── split file into label sections ────────────────────────────────────────
    sections: dict[str, str] = {}  # label → section content (text after label line)
    label_positions = list(_RE_VARIANT_LABEL.finditer(content))
    for i, lm in enumerate(label_positions):
        label = lm.group(1).lower()
        start = lm.end()
        end = label_positions[i + 1].start() if i + 1 < len(label_positions) else len(content)
        sections[label] = content[start:end]

    def _parse_section(section_content: str, depth: int = 0) -> LaunchVariant | None:
        """Extract a LaunchVariant from a label's section content.

        *depth* limits recursion when a section contains a nested sub-menu
        (e.g. mi1's scummvm section that has Original vs Special Edition tracks).
        """
        for line in section_content.splitlines():
            line = line.strip()
            if _RE_VARIANT_SCUMMVM.search(line):
                path_m = _RE_VARIANT_SCUMMVM_PATH.search(line)
                scummvm_path = path_m.group(1) if path_m else ""
                # Game id is the last token that doesn't start with '-'
                tokens = line.split()
                scummvm_id = ""
                for tok in reversed(tokens):
                    if not tok.startswith("-"):
                        scummvm_id = tok
                        break
                # Extra args: --option=value or --option value pairs
                extra: list[str] = []
                for tok in tokens:
                    if tok.startswith("--language="):
                        extra.append(tok)
                return LaunchVariant(
                    label="",  # filled in by caller
                    engine="scummvm",
                    scummvm_id=scummvm_id,
                    scummvm_path=scummvm_path,
                    extra_args=extra,
                )
            if _RE_VARIANT_DOSBOX.search(line):
                conf_m = _RE_VARIANT_CONF.search(line)
                conf_linux = conf_m.group(1) if conf_m else "dosbox_linux.conf"
                conf_macos = _RE_LINUX_CONF.sub(r'\1', conf_linux)
                return LaunchVariant(
                    label="",  # filled in by caller
                    engine="dosbox",
                    conf=conf_macos,
                )
        # No direct command found — check for a nested sub-menu and use its
        # first reachable label (handles mi1's nested ScummVM track choice).
        if depth == 0:
            sub_m = _RE_VARIANT_GOTO.search(section_content)
            if sub_m:
                sub_label = sub_m.group(2).lower()
                if sub_label != "end":
                    sub_section = sections.get(sub_label, "")
                    return _parse_section(sub_section, depth=1)
        return None

    variants: list[LaunchVariant] = []

    if echo_entries and goto_map:
        # ── menu-driven script ────────────────────────────────────────────────
        for key, desc in echo_entries:
            target = goto_map.get(key, "")
            if not target or target == "end":
                continue  # quit button or unrouted
            section = sections.get(target, "")
            v = _parse_section(section)
            if v is not None:
                v.label = desc
                variants.append(v)
    else:
        # ── direct launch (no menu) — look for a top-level ScummVM call ──────
        # This covers games like 120Deg / gnomer that bypass the menu and go
        # straight to ScummVM.  We return a single variant so the native
        # launcher knows the correct path + game id (otherwise it would fall
        # back to scummvm.txt which may not have an entry for these titles).
        main_body = content
        # Strip everything before the first `: label` section (boilerplate)
        first_label = _RE_VARIANT_LABEL.search(content)
        if first_label:
            main_body = content[:first_label.start()]
        v = _parse_section(main_body)
        if v is not None:
            v.label = "ScummVM"
            variants.append(v)

    return variants


# ── library ──────────────────────────────────────────────────────────────────

class GameLibrary:
    """
    Loads and caches a game catalogue from an eXo collection.

    Parameters
    ----------
    root : str
        Absolute path to the collection root (the folder containing eXo/,
        xml/, Images/).
    xml_mode : str
        Which XML variant to load.  Available modes depend on the project type;
        ``"auto"`` always works and picks the best available file.
    config : ProjectConfig or Collection, optional
        Describes the collection's path layout.  Accepts a ProjectConfig or a
        Collection instance (core/collections/); defaults to eXoDOS for
        backward compatibility.
    """

    def __init__(self, root: str, xml_mode: str = "auto",
                 config: ProjectConfig | Collection | None = None):
        self.root = root
        self.xml_mode = xml_mode
        from core.as_collection import as_collection
        self._collection = as_collection(config)
        self._config = self._collection.config

        self.games: list[Game] = []
        self._by_id: dict[str, Game] = {}
        self._emulator_map: dict[str, str] = {}        # lower(title) → emulator cmd
        self._exception_emu_map: dict[str, str] = {}   # game_dir.lower() → emulator (exception.sh, highest priority)
        self._wine_notes: dict[str, str] = {}          # lower(title) → macOS compat warning
        self._exception_wine_notes: dict[str, str] = {} # game_dir.lower() → macOS compat warning (exception.sh games)

        self._image_base = self._config.abs_image_base(root)
        self._dos_base   = self._config.abs_scripts(root)
        self._zip_base   = self._config.abs_game_data(root)
        self._aria: dict[str, _aria_index.GameEntry] = {}
        self._search_index = SearchIndex()

    @property
    def config(self) -> ProjectConfig:
        return self._config

    # ── public ────────────────────────────────────────────────────────────────

    def load(self, force_reload: bool = False,
             should_stop: Callable[[], bool] | None = None) -> None:
        """
        Parse XML and build the game list. Call once at startup.

        On repeated launches with unchanged collection files the resolved data is
        served from a pickle cache in ~/.cache/exogui/library/, skipping the XML
        parse, image directory walk, extras scan, and media resolution entirely.
        Only installation state (installed / zip_present) is always re-checked via
        the fast os.scandir path.

        Pass force_reload=True (e.g. from the Refresh action) to bypass the cache.

        should_stop is an optional poll (e.g. QThread.isInterruptionRequested);
        once it returns True the load raises LoadAbortedError at the next stage
        boundary, so a worker QThread can exit before the app tears it down
        (destroying a running QThread makes Qt qFatal -> abort()).
        """
        def stop() -> None:
            if should_stop is not None and should_stop():
                raise LoadAbortedError()

        stop()
        if not force_reload and self._try_load_cache():
            stop()
            self._load_aria_index()
            stop()
            self._collection.resolve_installation(self)
            stop()
            self._collection.resolve_platform_availability(self)
            return

        # Full load path ───────────────────────────────────────────────────────
        stop()
        self._collection.load_emulator_map(self)
        stop()
        self._load_aria_index()
        stop()
        # shortcut: submitted parse/index jobs always run to completion before
        # the next boundary check sees the interruption; upgrade by threading
        # should_stop into _parse_xml's loop if the XML parse ever gets slow.
        with ThreadPoolExecutor(max_workers=2) as pool:
            xml_f   = pool.submit(self._parse_xml)
            image_f = pool.submit(self._index_image_files)
            xml_f.result()                   # re-raises on parse error
            type_files = image_f.result()

        stop()
        self._collection.resolve_installation(self)
        stop()
        self._collection.resolve_platform_availability(self)
        stop()
        self._collection.load_exception_variants(self)
        stop()
        self._resolve_manuals()
        stop()
        self._resolve_images(type_files)
        stop()
        self._resolve_extras()
        stop()
        self._resolve_collection_media()
        stop()
        self._rebuild_search_index()
        stop()
        self._save_cache()

    def search(self, query: str) -> list[Game]:
        """Return games whose title, genre, developer, or publisher contain *query*."""
        matched_ids = self._search_index.search(query)
        return [self._by_id[gid] for gid in matched_ids if gid in self._by_id]

    def filter_by_genre(self, genre: str) -> list[Game]:
        if not genre:
            return self.games
        g = genre.lower()
        return [gm for gm in self.games if g in gm.genre.lower()]

    def filter_installed(self) -> list[Game]:
        return [g for g in self.games if g.installed]

    def all_genres(self) -> list[str]:
        genres: set[str] = set()
        for g in self.games:
            genres.update(g.genres)
        return sorted(genres)

    def all_years(self) -> list[int]:
        return sorted({g.release_year for g in self.games if g.release_year})

    def all_ratings(self) -> list[str]:
        return sorted({g.rating for g in self.games if g.rating})

    def all_play_modes(self) -> list[str]:
        """Return unique individual play-mode values (semicolon-separated in XML)."""
        modes: set[str] = set()
        for g in self.games:
            for m in g.play_mode.split(";"):
                m = m.strip()
                if m:
                    modes.add(m)
        return sorted(modes)

    def get_by_id(self, game_id: str) -> Game | None:
        return self._by_id.get(game_id)

    # ── disk cache ────────────────────────────────────────────────────────────

    def _cache_key(self) -> str:
        """
        MD5 fingerprint of the files that affect the fully-resolved game list.
        Any mtime change invalidates the cache for this project.
        The platform string is included so macOS and Linux caches never collide
        even when the collection lives on a shared drive.
        """
        if _IS_LINUX:
            emu_files = ["dosbox_linux.txt"]
        elif _IS_WINDOWS:
            emu_files = ["dosbox.txt"]
        else:
            # macOS reads both: dosbox_macos.txt for explicit overrides,
            # dosbox_linux.txt as fallback translated via emulator_macos_map.txt.
            emu_files = ["dosbox_macos.txt", "dosbox_linux.txt"]
        paths = [
            self._config.xml_path(self.root, self.xml_mode),
            self._image_base,
            self._dos_base,
            self._config.abs_music_base(self.root),
            self._config.abs_video_base(self.root),
            *[os.path.join(self.root, "eXo", "util", f) for f in emu_files],
        ]
        parts = [self._config.id, self.xml_mode, str(_CACHE_VERSION), sys.platform]
        for p in paths:
            parts.append(_safe_mtime_token(p))
        return hashlib.md5("|".join(parts).encode()).hexdigest()

    def _cache_path(self) -> str:
        return os.path.join(_CACHE_BASE, f"{self._config.id}_{self._cache_key()}.pkl")

    def _try_load_cache(self) -> bool:
        """
        Attempt to load pre-resolved game data from disk.
        Returns True and populates self.games / self._by_id on success.
        Silent on any error (corrupt file, version mismatch, etc.).
        """
        try:
            path = self._cache_path()
            if not os.path.exists(path):
                return False
            with open(path, "rb") as fh:
                data = pickle.load(fh)
            if data.get("version") != _CACHE_VERSION:
                return False
            self.games  = data["games"]
            self._by_id = data["by_id"]
            self._rebuild_search_index()
            return True
        except Exception:
            return False

    def _save_cache(self) -> None:
        """
        Persist fully-resolved game data to disk for use on the next launch.
        Removes any stale cache files for this project config first.
        Silent on any error (disk full, permissions, etc.).
        """
        try:
            os.makedirs(_CACHE_BASE, exist_ok=True)
            path   = self._cache_path()
            prefix = f"{self._config.id}_"
            # Evict stale cache files for this project
            for fname in os.listdir(_CACHE_BASE):
                if fname.startswith(prefix) and fname != os.path.basename(path):
                    with contextlib.suppress(OSError):
                        os.remove(os.path.join(_CACHE_BASE, fname))
            with open(path, "wb") as fh:
                pickle.dump(
                    {"version": _CACHE_VERSION, "games": self.games, "by_id": self._by_id},
                    fh,
                    protocol=pickle.HIGHEST_PROTOCOL,
                )
        except Exception:
            pass

    def _rebuild_search_index(self) -> None:
        """Rebuild the search index from self.games (called after cache load or full load)."""
        self._search_index.clear()
        for game in self.games:
            if game.id:
                self._search_index.add_game(
                    game.id, game.title, game.genre, game.developer, game.publisher
                )

    # ── private ───────────────────────────────────────────────────────────────

    def _parse_xml(self) -> None:
        xml_path = self._config.xml_path(self.root, self.xml_mode)
        dbg(f"[{self._config.id}] XML: configured path = {xml_path}")

        if not os.path.exists(xml_path):
            # Try all other configured XML variants
            for variant in self._config.xml_variants.values():
                candidate = os.path.join(self.root, *variant.replace("\\", "/").split("/"))
                if os.path.exists(candidate):
                    dbg(f"[{self._config.id}] XML: found via variant fallback = {candidate}")
                    xml_path = candidate
                    break

        if not os.path.exists(xml_path):
            # Auto-discover: search Data/Platforms/ and xml/ for any matching XML.
            # Tries platform_tag-named file first, then any XML in those dirs.
            tag = self._config.platform_tag
            dbg(f"[{self._config.id}] XML: configured path missing — scanning for '{tag}.xml'")
            for search_dir in [
                os.path.join(self.root, "Data", "Platforms"),
                os.path.join(self.root, "xml"),
                os.path.join(self.root, "xml", "all"),
            ]:
                if not os.path.isdir(search_dir):
                    continue
                exact = os.path.join(search_dir, f"{tag}.xml")
                if os.path.exists(exact):
                    dbg(f"[{self._config.id}] XML: auto-discovered = {exact}")
                    xml_path = exact
                    break
                for fname in sorted(os.listdir(search_dir)):
                    if not fname.startswith((".", "_")) and fname.lower().endswith(".xml"):
                        xml_path = os.path.join(search_dir, fname)
                        dbg(f"[{self._config.id}] XML: auto-discovered (first match) = {xml_path}")
                        break
                if os.path.exists(xml_path):
                    break

        if not os.path.exists(xml_path):
            dbg(f"[{self._config.id}] XML: not found anywhere — ET.parse will raise")

        dbg(f"[{self._config.id}] XML: parsing {xml_path}")
        try:
            tree = ET.parse(xml_path)
        except ET.ParseError as exc:
            dbg(f"[{self._config.id}] XML parse error: {xml_path}: {exc}")
            raise RuntimeError(f"Malformed XML at {xml_path}: {exc}") from exc
        except OSError as exc:
            dbg(f"[{self._config.id}] Cannot read XML: {xml_path}: {exc}")
            raise RuntimeError(f"Cannot read XML at {xml_path}: {exc}") from exc
        root = tree.getroot()

        for elem in root.findall("Game"):
            self._collection.parse_game(elem, self)

        self.games.sort(key=lambda g: g.sort_title.lower())

    def _load_aria_index(self) -> None:
        """Load the torrent index file into a gamename → GameEntry dict."""
        index_path = self._config.aria_index_path(self.root)
        dbg(f"[{self._config.id}] aria index: loading from {index_path}")
        self._aria = _aria_index.load_index(index_path)
        dbg(f"[{self._config.id}] aria index: {len(self._aria)} entries")

    def _resolve_images(self, type_files: dict | None = None) -> None:
        """Find box-art and screenshot images for each game.

        *type_files* may be a pre-built index from _index_image_files() (used
        when it was computed in parallel with XML parsing).
        """
        if type_files is None:
            type_files = self._index_image_files()

        for game in self.games:
            image_bases = self._image_candidate_bases(game)
            single_candidates = self._candidate_stem_groups(image_bases, _SINGLE_IMAGE_INDEXES)
            screenshot_candidates = self._candidate_stem_groups(image_bases, _SCREENSHOT_INDEXES)

            for img_type_key in IMAGE_TYPES:
                match = self._first_image_match(type_files.get(img_type_key, StemLookupIndex()), single_candidates)
                if match:
                    game.image_paths[img_type_key] = match

            shots: list[str] = []
            seen_shots: set[str] = set()
            for img_type_key in _SCREENSHOT_IMAGE_TYPES:
                for shot in self._all_image_matches(type_files.get(img_type_key, StemLookupIndex()), screenshot_candidates):
                    if shot not in seen_shots:
                        shots.append(shot)
                        seen_shots.add(shot)
            game.image_paths["screenshots"] = shots  # type: ignore[assignment]

            gallery: list[str] = []
            seen_gallery: set[str] = set()
            for img_type_key in _DETAIL_GALLERY_IMAGE_TYPES:
                for image in self._all_image_matches(type_files.get(img_type_key, StemLookupIndex()), single_candidates):
                    if image not in seen_gallery:
                        gallery.append(image)
                        seen_gallery.add(image)
            game.image_paths["gallery"] = gallery  # type: ignore[assignment]

            for img_type_key in _COVER_IMAGE_TYPES:
                match = self._first_image_match(type_files.get(img_type_key, StemLookupIndex()), single_candidates)
                if match:
                    game.image_paths["cover"] = match
                    break

    def _index_image_files(self) -> dict[str, StemLookupIndex]:
        """Recursively index supported image files by LaunchBox image category."""
        collected: dict[str, list[tuple[str, str]]] = {}
        if not os.path.isdir(self._image_base):
            return {}

        for dirpath, _, filenames in os.walk(self._image_base):
            rel_dir = os.path.relpath(dirpath, self._image_base)
            if rel_dir == ".":
                continue
            top_level = rel_dir.split(os.sep, 1)[0]
            img_type_key = next(
                (key for key, folder in IMAGE_TYPES.items() if folder == top_level),
                None,
            )
            if not img_type_key:
                continue

            files = collected.setdefault(img_type_key, [])
            for fname in filenames:
                if fname.startswith("._"):
                    continue
                stem, ext = os.path.splitext(fname)
                if ext.lower() not in IMAGE_EXTENSIONS:
                    continue
                files.append((stem, os.path.join(dirpath, fname)))

        image_base = self._image_base

        def _image_sort_key(path: str) -> tuple:
            rel = os.path.relpath(path, image_base)
            return (len(rel.split(os.sep)), rel.lower())

        return {
            img_type_key: self._build_stem_lookup(entries, sort_key=_image_sort_key)
            for img_type_key, entries in collected.items()
        }

    def _index_flat_media_files(self, base_dir: str, extensions: tuple[str, ...]) -> StemLookupIndex:
        if not base_dir or not os.path.isdir(base_dir):
            return StemLookupIndex()
        entries: list[tuple[str, str]] = []
        try:
            for fname in os.listdir(base_dir):
                if fname.startswith("._") or fname.startswith("."):
                    continue
                stem, ext = os.path.splitext(fname)
                if ext.lower() not in extensions:
                    continue
                entries.append((stem, os.path.join(base_dir, fname)))
        except OSError:
            return StemLookupIndex()
        return self._build_stem_lookup(entries, sort_key=lambda path: os.path.basename(path).lower())

    def _build_stem_lookup(
        self,
        entries: list[tuple[str, str]],
        sort_key,
    ) -> StemLookupIndex:
        exact: dict[str, list[str]] = defaultdict(list)
        normalized_groups: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        skeleton_groups: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))

        for stem, path in entries:
            stem_key = stem.casefold()
            exact[stem_key].append(path)
            normalized_groups[_normalize_media_match_key(stem)][stem_key].append(path)
            skeleton_groups[_normalize_media_match_skeleton(stem)][stem_key].append(path)

        for matches in exact.values():
            matches.sort(key=sort_key)

        def finalize(groups: dict[str, dict[str, list[str]]]) -> dict[str, list[str]]:
            resolved: dict[str, list[str]] = {}
            for key, grouped_paths in groups.items():
                if len(grouped_paths) != 1:
                    continue
                only_paths = next(iter(grouped_paths.values()))
                resolved[key] = sorted(only_paths, key=sort_key)
            return resolved

        return StemLookupIndex(
            exact=dict(exact),
            normalized=finalize(normalized_groups),
            skeleton=finalize(skeleton_groups),
        )

    def _candidate_stem_groups(
        self,
        base_stems: list[str],
        indexes: tuple[str, ...] | None = None,
    ) -> list[CandidateStemGroup]:
        groups: list[CandidateStemGroup] = []
        for stem in _unique_nonempty(base_stems):
            candidates = (*(f"{stem}-{idx}" for idx in indexes or ()), stem)
            groups.append(
                CandidateStemGroup(
                    exact=tuple(candidate.casefold() for candidate in candidates),
                    normalized=tuple(_normalize_media_match_key(candidate) for candidate in candidates),
                    skeleton=tuple(_normalize_media_match_skeleton(candidate) for candidate in candidates),
                )
            )
        return groups

    def _first_image_match(
        self,
        files: StemLookupIndex,
        candidate_groups: list[CandidateStemGroup],
    ) -> str:
        matches = self._best_media_matches(files, candidate_groups)
        if matches:
            return matches[0]
        return ""

    def _all_image_matches(
        self,
        files: StemLookupIndex,
        candidate_groups: list[CandidateStemGroup],
    ) -> list[str]:
        return self._best_media_matches(files, candidate_groups)

    def _best_media_matches(
        self,
        index: StemLookupIndex,
        candidate_groups: list[CandidateStemGroup],
    ) -> list[str]:
        for candidates in candidate_groups:
            exact_matches = self._collect_media_matches(index.exact, list(candidates.exact))
            if exact_matches:
                return exact_matches

            normalized_matches = self._collect_media_matches(index.normalized, list(candidates.normalized))
            if normalized_matches:
                return normalized_matches

            skeleton_matches = self._collect_media_matches(index.skeleton, list(candidates.skeleton))
            if skeleton_matches:
                return skeleton_matches
        return []

    def _collect_media_matches(self, index: dict[str, list[str]], lookup_keys: list[str]) -> list[str]:
        matches: list[str] = []
        seen: set[str] = set()
        for key in lookup_keys:
            for path in index.get(key, ()):
                if path in seen:
                    continue
                seen.add(path)
                matches.append(path)
        return matches

    def _yearful_media_bases(self, game: Game) -> list[str]:
        candidates: list[str] = []
        if game.launch_stem:
            candidates.append(game.launch_stem)
        if game.gamename:
            candidates.append(game.gamename)
        if game.release_year:
            candidates.append(f"{game.title} ({game.release_year})")
        return _unique_nonempty(candidates)

    def _image_candidate_bases(self, game: Game) -> list[str]:
        candidates: list[str] = []
        for stem in self._yearful_media_bases(game):
            candidates.append(_strip_name_year(stem))
            candidates.append(stem)
        candidates.append(_strip_name_year(game.title))
        candidates.append(game.title)
        return _unique_nonempty(candidates)

    def _collection_media_candidate_bases(self, game: Game) -> list[str]:
        candidates = self._yearful_media_bases(game)
        if not candidates and game.title:
            candidates.append(game.title)
        return _unique_nonempty(candidates)

    def _resolve_manuals(self) -> None:
        """Resolve each game's manual_path to an absolute path; clear it if the file is missing."""
        for game in self.games:
            if not game.manual_path:
                game.manual_abs_path = ""
                continue
            abs_path = os.path.join(self.root, *game.manual_path.split("/"))
            game.manual_abs_path = abs_path if os.path.exists(abs_path) else ""

    def _resolve_collection_media(self) -> None:
        """Load collection-level music and video files that match each game."""
        music_index = self._index_flat_media_files(
            self._config.abs_music_base(self.root),
            _COLLECTION_MUSIC_EXTENSIONS,
        )
        video_index = self._index_flat_media_files(
            self._config.abs_video_base(self.root),
            _COLLECTION_VIDEO_EXTENSIONS,
        )

        for game in self.games:
            candidate_groups = self._candidate_stem_groups(self._collection_media_candidate_bases(game))
            media_items = list(game.extras)
            seen_paths = {extra.path for extra in media_items}

            for path in self._all_image_matches(video_index, candidate_groups):
                if path in seen_paths:
                    continue
                stem, ext = os.path.splitext(os.path.basename(path))
                media_items.append(Extra(name=stem, path=path, kind="video", ext=ext.lstrip(".").lower()))
                seen_paths.add(path)

            for path in self._all_image_matches(music_index, candidate_groups):
                if path in seen_paths:
                    continue
                stem, ext = os.path.splitext(os.path.basename(path))
                media_items.append(Extra(name=stem, path=path, kind="audio", ext=ext.lstrip(".").lower()))
                seen_paths.add(path)

            game.extras = media_items

    def _resolve_extras(self) -> None:
        """Load videos, documents, and other Extras/ files for each game."""
        for game in self.games:
            if not game.game_dir:
                continue
            extras_dir = os.path.join(self._dos_base, game.game_dir, "Extras")
            if not os.path.isdir(extras_dir):
                continue
            items: list[Extra] = []
            try:
                for fname in sorted(os.listdir(extras_dir)):
                    if fname.startswith("._") or fname.startswith("."):
                        continue
                    ext = os.path.splitext(fname)[1].lower()
                    if ext in _EXTRA_SKIP_EXTS:
                        continue
                    kind = EXTRA_KINDS.get(ext.lstrip("."), "other")
                    items.append(Extra(
                        name=os.path.splitext(fname)[0],
                        path=os.path.join(extras_dir, fname),
                        kind=kind,
                        ext=ext.lstrip("."),
                    ))
            except OSError:
                pass
            game.extras = items

    def refresh_game_extras(self, game: Game) -> None:
        """Re-scan extras, music, and video for one game after installation."""
        items: list[Extra] = []
        if game.game_dir:
            extras_dir = os.path.join(self._dos_base, game.game_dir, "Extras")
            if os.path.isdir(extras_dir):
                try:
                    for fname in sorted(os.listdir(extras_dir)):
                        if fname.startswith("._") or fname.startswith("."):
                            continue
                        ext = os.path.splitext(fname)[1].lower()
                        if ext in _EXTRA_SKIP_EXTS:
                            continue
                        kind = EXTRA_KINDS.get(ext.lstrip("."), "other")
                        items.append(Extra(
                            name=os.path.splitext(fname)[0],
                            path=os.path.join(extras_dir, fname),
                            kind=kind,
                            ext=ext.lstrip("."),
                        ))
                except OSError:
                    pass
        game.extras = items

        music_index = self._index_flat_media_files(
            self._config.abs_music_base(self.root),
            _COLLECTION_MUSIC_EXTENSIONS,
        )
        video_index = self._index_flat_media_files(
            self._config.abs_video_base(self.root),
            _COLLECTION_VIDEO_EXTENSIONS,
        )
        candidate_groups = self._candidate_stem_groups(
            self._collection_media_candidate_bases(game)
        )
        media_items = list(game.extras)
        seen_paths = {e.path for e in media_items}

        for path in self._all_image_matches(video_index, candidate_groups):
            if path not in seen_paths:
                stem, ext = os.path.splitext(os.path.basename(path))
                media_items.append(Extra(name=stem, path=path, kind="video",
                                         ext=ext.lstrip(".").lower()))
                seen_paths.add(path)

        for path in self._all_image_matches(music_index, candidate_groups):
            if path not in seen_paths:
                stem, ext = os.path.splitext(os.path.basename(path))
                media_items.append(Extra(name=stem, path=path, kind="audio",
                                         ext=ext.lstrip(".").lower()))
                seen_paths.add(path)

        game.extras = media_items
