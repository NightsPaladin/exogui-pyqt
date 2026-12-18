"""Collection ABC — path layout (embedded ProjectConfig) + per-collection behavior.

Default implementations are verbatim re-homes of the current logic in
core/game_library.py, core/launcher/, core/torrent.py, and
core/launcher/launcher.py.  Subclasses override the hooks that differ.
"""

from __future__ import annotations

import os
import re
import sys
from abc import ABC
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from core.debug import dbg
from core.game_library import Game, GameLibrary
from core.torrent import default_is_lite

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

    from core.project import ProjectConfig

# ── pre-compiled patterns (mirror of core.game_library) ──────────────────────

_RE_YEAR_SUFFIX = re.compile(r"\s*\(\d{4}\)\s*$")
_RE_RELEASE_YEAR = re.compile(r"(\d{4})")

# Exception.bsh variant-menu parsing (mirror of core.game_library)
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

_IS_LINUX   = sys.platform.startswith("linux")
_IS_WINDOWS = sys.platform == "win32"

# Path to the plain-text mapping file that lives alongside this package.
_APP_DIR              = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MACOS_MAP_PATH       = os.path.join(_APP_DIR, "emulator_macos_map.txt")


@dataclass
class LaunchVariant:
    """One launch option parsed from an exception.bsh / exception.msh file."""
    label: str              # human-readable from echo line e.g. "DOSBox (EGA)"
    engine: str             # "dosbox" | "scummvm"
    conf: str = ""          # DOSBox: macOS conf filename override e.g. "dosboxH.conf"
    scummvm_id: str = ""    # ScummVM: game id e.g. "mortevielle"
    scummvm_path: str = ""  # ScummVM: path relative to collection eXo/ dir
    extra_args: list = field(default_factory=list)  # e.g. ["--language=en"]


def _text(element: ET.Element, tag: str, default: str = "") -> str:
    node = element.find(tag)
    if node is not None and node.text:
        return node.text.strip()
    return default


def _launch_stem_from_path(rel_path: str) -> str:
    cleaned = rel_path.replace("\\", "/").strip()
    if not cleaned:
        return ""
    return os.path.splitext(os.path.basename(cleaned))[0].strip()


def _list_subdirs(path: str) -> list[str]:
    """Return sorted child directory names, or ``[]`` if the directory is unreadable."""
    try:
        return sorted(
            name for name in os.listdir(path)
            if os.path.isdir(os.path.join(path, name))
        )
    except OSError:
        return []


def _iter_text_lines(path: str, *, encoding: str = "utf-8", errors: str = "replace") -> list[str]:
    """Return text lines from an optional collection file, or ``[]`` on I/O failure."""
    try:
        with open(path, encoding=encoding, errors=errors) as fh:
            return fh.readlines()
    except OSError:
        return []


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


class Collection(ABC):
    """One eXo collection: path layout (config) + per-collection behavior.

    Attributes of the embedded ``ProjectConfig`` (``id``, ``display_name``,
    ``xml_path()``, ``abs_game_data()``, …) are proxied via ``__getattr__`` so
    existing call sites work unchanged.
    """

    config: ProjectConfig  # class attribute, set by each subclass

    # ── ProjectConfig attr proxy ──────────────────────────────────────────────

    def __getattr__(self, name: str) -> Any:  # Any, not object, or every proxy consumer fails mypy
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.config, name)

    # ── library layer (called by GameLibrary) ─────────────────────────────────

    def load_exception_variants(self, lib: GameLibrary) -> None:
        """
        Parse exception.bsh files in the scripts directory and populate
        game.launch_variants for any games that have them.

        Only runs for collections that use scripts (eXoDOS, eXoWin3x, etc.).
        Silently skips games whose exception file cannot be parsed.
        """
        if not lib._dos_base or not os.path.isdir(lib._dos_base):
            return
        # Build a fast lookup: game_dir.lower() → Game
        by_dir = {g.game_dir.lower(): g for g in lib.games if g.game_dir}
        for game_dir_name in os.listdir(lib._dos_base):
            key = game_dir_name.lower()
            if key not in by_dir:
                continue
            game = by_dir[key]
            for exc_name in ("exception.bsh", "exception.msh"):
                exc_path = os.path.join(lib._dos_base, game_dir_name, exc_name)
                if not os.path.isfile(exc_path):
                    continue
                try:
                    with open(exc_path, errors="replace") as fh:
                        content = fh.read()
                except OSError:
                    break
                variants = _parse_exception_variants(content)
                if variants:
                    game.launch_variants = variants
                    dbg(f"[{lib._config.id}] {game_dir_name}: {len(variants)} launch variant(s)")
                break  # only process first exception file found per game

    def load_emulator_map(self, lib: GameLibrary) -> None:
        """
        Load the platform-appropriate dosbox_*.txt → {lower_title: emulator_command}

        macOS:   eXo/util/dosbox_macos.txt  (bare commands: dosbox-staging, dosbox-x …)
        Linux:   eXo/util/dosbox_linux.txt  (flatpak invocations)
        Windows: eXo/util/dosbox.txt        (relative exe paths, e.g. staging0.82.0\\dosbox.exe)

        Entries use the format "Game Title (Year):emulator".
        The year suffix is stripped so we can match against XML titles.

        Also scans the Linux file on macOS to flag games that require
        Wine (Windows-only DOSBox variants unavailable on macOS).
        """
        if _IS_LINUX:
            primary_file = "dosbox_linux.txt"
        elif _IS_WINDOWS:
            primary_file = "dosbox.txt"
        else:
            primary_file = "dosbox_macos.txt"
        path = os.path.join(lib.root, "eXo", "util", primary_file)
        dbg(f"[{lib._config.id}] emulator map: looking for {primary_file} at {path}")
        if os.path.exists(path):
            with open(path, errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if ":" not in line:
                        continue
                    title_with_year, _, emulator = line.partition(":")
                    title = _RE_YEAR_SUFFIX.sub("", title_with_year).strip()
                    emu = emulator.strip()
                    lib._emulator_map[title.lower()] = emu
                    lib._emulator_map[title_with_year.strip().lower()] = emu
            dbg(f"[{lib._config.id}] emulator map: loaded {len(lib._emulator_map)} entries from {primary_file}")
        else:
            dbg(f"[{lib._config.id}] emulator map: {primary_file} not found")

        # On macOS: supplement _emulator_map from dosbox_linux.txt translated via
        # emulator_macos_map.txt.  Fills in titles absent from dosbox_macos.txt and
        # is the sole source when dosbox_macos.txt does not exist at all.
        # An explicit dosbox_macos.txt entry always wins (checked via `not in` guard).
        if not _IS_LINUX and not _IS_WINDOWS:
            linux_path = os.path.join(lib.root, "eXo", "util", "dosbox_linux.txt")
            if os.path.exists(linux_path):
                with open(linux_path, errors="replace") as fh:
                    for raw in fh:
                        line = raw.strip()
                        if ":" not in line:
                            continue
                        title_with_year, _, linux_cmd = line.partition(":")
                        title = _RE_YEAR_SUFFIX.sub("", title_with_year).strip()
                        title_key = title.lower()
                        year_key = title_with_year.strip().lower()
                        if title_key not in lib._emulator_map:
                            macos_name = _map_linux_cmd_to_macos(linux_cmd.strip())
                            if macos_name:
                                lib._emulator_map[title_key] = macos_name
                                lib._emulator_map[year_key] = macos_name
                dbg(f"[{lib._config.id}] emulator map: {len(lib._emulator_map)} entries after Linux supplement")

        # Scan exception.sh/bsh files in the !dos directory for games that invoke
        # the Wine flatpak with a Windows DOSBox ECE binary.
        #
        # Linux:  update the emulator map so the correct Wine-annotated name is
        #         displayed (these games have a misleading native entry in
        #         dosbox_linux.txt that the exception.sh overrides at runtime).
        #
        # macOS:  the game still runs via native DOSBox (dosbox_macos.txt), but
        #         Windows-only helper utilities (e.g. Dune2MouseHelper.exe) won't
        #         work.  Record a compat note so the UI can warn the user.
        if _IS_LINUX or not _IS_WINDOWS:
            _re_wine_ece = re.compile(
                r"com\.retro_exo\.wine\b.*?emulators/dosbox/([^/\"'\s\\]+)/dosbox\.exe",
                re.IGNORECASE,
            )
            dos_dir = lib._config.abs_scripts(lib.root)
            dbg(f"[{lib._config.id}] scanning for exception.sh in: {dos_dir}")
            if os.path.isdir(dos_dir):
                for game_dir in os.listdir(dos_dir):
                    for exc_name in ("exception.sh", "exception.bsh"):
                        exc_path = os.path.join(dos_dir, game_dir, exc_name)
                        if not os.path.isfile(exc_path):
                            continue
                        try:
                            with open(exc_path, errors="replace") as f:
                                content = f.read()
                        except OSError:
                            break
                        m = _re_wine_ece.search(content)
                        if m:
                            variant = m.group(1)  # e.g. "ece4230"
                            if _IS_LINUX:
                                canonical = (
                                    f"flatpak run com.retro_exo.wine "
                                    f"emulators/dosbox/{variant.lower()}/dosbox.exe"
                                )
                                lib._emulator_map[game_dir.lower()] = canonical
                                lib._exception_emu_map[game_dir.lower()] = canonical
                            else:
                                # macOS: native DOSBox is used instead; warn that
                                # Windows-only helper utilities won't be available.
                                lib._exception_wine_notes[game_dir.lower()] = (
                                    f"Originally runs Windows DOSBox ({variant}) via Wine — "
                                    "native DOSBox is used on macOS; helper utilities and "
                                    "some features may not work correctly"
                                )
                        break  # only process first exception file found per game

        # (Windows-only DOSBox variants).  These are flagged with a compat note.
        if not _IS_LINUX and not _IS_WINDOWS:
            _emu_notes = {
                "gunstick_dosbox": (
                    "Requires GunStick DOSBox (Windows-only) — "
                    "light gun peripheral support is unavailable on macOS"
                ),
                "daum": (
                    "Requires DOSBox DAUM (Windows-only) — "
                    "3DFX Glide emulation is unavailable on macOS; game may not run correctly"
                ),
            }
            linux_path = os.path.join(lib.root, "eXo", "util", "dosbox_linux.txt")
            if os.path.exists(linux_path):
                with open(linux_path, errors="replace") as fh:
                    for raw in fh:
                        line = raw.strip()
                        if "wine" not in line.lower() or ":" not in line:
                            continue
                        title_with_year, _, cmd = line.partition(":")
                        title = _RE_YEAR_SUFFIX.sub("", title_with_year).strip()
                        note = "Requires Windows-only DOSBox variant — may not run correctly on macOS"
                        for key, specific_note in _emu_notes.items():
                            if key.lower() in cmd.lower():
                                note = specific_note
                                break
                        lib._wine_notes[title.lower()] = note
                        lib._wine_notes[title_with_year.strip().lower()] = note

    def parse_game(self, elem, lib: GameLibrary) -> Game | None:
        """Parse one XML <Game> element and append it to the library.

        Returns the new :class:`Game`, or ``None`` if the element is skipped
        (no title, or a utility/admin entry).
        """
        title = _text(elem, "Title")
        if not title:
            return None

        release_str = _text(elem, "ReleaseDate")
        year = 0
        if release_str:
            m = _RE_RELEASE_YEAR.match(release_str)
            if m:
                year = int(m.group(1))

        community_rating_str = _text(elem, "CommunityStarRating", "0")
        try:
            community_rating = float(community_rating_str)
        except ValueError:
            community_rating = 0.0

        max_players_str = _text(elem, "MaxPlayers", "1")
        try:
            max_players = int(max_players_str)
        except ValueError:
            max_players = 1

        sort_title = _text(elem, "SortTitle") or title

        game = Game(
            id=_text(elem, "ID"),
            title=title,
            sort_title=sort_title,
            app_path=_text(elem, "ApplicationPath"),
            root_folder=_text(elem, "RootFolder"),
            platform=_text(elem, "Platform"),
            genre=_text(elem, "Genre"),
            developer=_text(elem, "Developer"),
            publisher=_text(elem, "Publisher"),
            release_year=year,
            rating=_text(elem, "Rating"),
            community_rating=community_rating,
            notes=_text(elem, "Notes"),
            series=_text(elem, "Series"),
            play_mode=_text(elem, "PlayMode"),
            max_players=max_players,
            source=_text(elem, "Source"),
            launch_stem=_launch_stem_from_path(_text(elem, "ApplicationPath")),
            manual_path=_text(elem, "ManualPath").replace("\\", "/"),
            wikipedia_url=_text(elem, "WikipediaURL"),
            release_type=_text(elem, "ReleaseType"),
        )

        # Derive game_dir from RootFolder
        # e.g. "eXo\eXoDOS\!dos\captlsm" → "captlsm"
        # (some XML entries carry a trailing slash — strip it first)
        root_folder_unix = game.root_folder.replace("\\", "/").rstrip("/")
        game.game_dir = root_folder_unix.split("/")[-1] if root_folder_unix else ""

        # Skip utility/admin entries — collection placeholders and setup
        # shortcuts that are not launchable games.  Two known forms:
        #   • RootFolder starts with ".." (eXoDOS: "Setup eXoDOS" shortcut)
        #   • ApplicationPath is empty (eXoWin3x, eXoAppleIIGS, etc.)
        # All real games have a non-empty ApplicationPath.
        if not game.app_path or root_folder_unix.startswith(".."):
            return None

        # Emulator lookup by priority: exception.sh override > XML title > launch_stem > game_dir > default
        _emu_lookup_keys = [
            ("exception_emu_map", game.game_dir.lower()),
            ("_emulator_map", title.lower()),
            ("_emulator_map", game.launch_stem.lower()),
            ("_emulator_map", game.game_dir.lower()),
        ]
        game.emulator = lib._config.default_emulator
        for source, key in _emu_lookup_keys:
            if source == "exception_emu_map":
                game.emulator = lib._exception_emu_map.get(key)
            else:
                game.emulator = lib._emulator_map.get(key)
            if game.emulator:
                break

        # macOS compatibility note (e.g. Wine-dependent games).
        # exception.sh-detected Wine games are keyed by game_dir (highest
        # priority); dosbox_linux.txt-detected Wine games are keyed by title.
        game.compat_note = lib._exception_wine_notes.get(
            game.game_dir.lower(),
            lib._wine_notes.get(title.lower(), ""),
        )

        lib.games.append(game)
        if game.id:
            lib._by_id[game.id] = game
        return game

    def resolve_installation(self, lib: GameLibrary) -> None:
        """
        For each game, set:
        - ``gamename``      — the launch-script stem (title + year), e.g.
                              ``"Dune 2 - The Building of a Dynasty (1992)"``.
                              Used to locate the ZIP file and torrent index entry.
        - ``installed``     — True if the extracted game data directory exists.
        - ``zip_present``   — True if the ZIP archive is on disk.  False in Lite
                              mode when only metadata has been downloaded.
        - ``download_size_str`` — human-readable size from the torrent index when
                              the ZIP is absent; empty string otherwise.

        Uses a single os.scandir pass over game_data_base to build installed_dirs and
        zip_stems sets, replacing per-game os.path.isdir / os.path.isfile calls.
        Similarly pre-scans _dos_base to build a gamename_map.
        """
        game_data_base = lib._zip_base
        dbg(f"[{lib._config.id}] resolve_installation: game_data_base = {game_data_base}")
        dbg(f"[{lib._config.id}] resolve_installation: scripts_base   = {lib._dos_base}")

        # ── Pre-scan game_data_base once: collect installed dirs and ZIP stems ──
        installed_dirs: set[str] = set()
        zip_stems: set[str] = set()
        try:
            with os.scandir(game_data_base) as it:
                for entry in it:
                    if entry.is_dir():
                        installed_dirs.add(entry.name)
                    elif entry.is_file() and entry.name.lower().endswith(".zip"):
                        zip_stems.add(os.path.splitext(entry.name)[0])
        except OSError:
            pass
        dbg(f"[{lib._config.id}] resolve_installation: {len(installed_dirs)} installed dirs, {len(zip_stems)} ZIPs")

        # ── Pre-scan _dos_base once: build gamedir → gamename map ─────────────
        gamename_map: dict[str, str] = {}
        try:
            with os.scandir(lib._dos_base) as outer:
                for folder_entry in outer:
                    if not folder_entry.is_dir():
                        continue
                    folder_name = folder_entry.name
                    script_dir = folder_entry.path
                    try:
                        for fname in sorted(os.listdir(script_dir)):
                            if fname.startswith("._"):
                                continue
                            if fname.endswith((".bsh", ".msh", ".sh", ".command", ".bat")):
                                gamename_map[folder_name] = os.path.splitext(fname)[0]
                                break
                    except OSError:
                        pass
        except OSError:
            pass

        for game in lib.games:
            if not game.game_dir:
                continue

            game.installed = game.game_dir in installed_dirs

            gamename = gamename_map.get(game.game_dir) or game.launch_stem
            game.gamename = gamename

            if gamename:
                game.zip_present = gamename in zip_stems
                if not game.zip_present:
                    aria_entry = lib._aria.get(gamename)
                    if aria_entry:
                        game.download_size_str = aria_entry.total_size_str
            else:
                # Cannot determine ZIP name: assume present so we don't show a
                # misleading "Download & Install" button
                game.zip_present = True

    def default_xml_mode(self, root: str, show_mature: bool) -> str:  # noqa: ARG002
        """
        Which XML variant to load when the user hasn't pinned one.

        Default: ``"auto"``.  The GUI family-preference rule
        (``show_mature → auto`` else family when available) lives in
        ``gui/main_window/window.py`` and is intentionally NOT a per-collection
        behavior.
        """
        return "auto"

    # ── launch layer (called by Launcher) ─────────────────────────────────────

    @property
    def can_native_launch(self) -> bool:
        """True for eXoDOS, eXoWin3x, eXoScummVM, eXoAppleIIGS. False for the
        other four (they keep the launch_helper.sh fallback)."""
        raise NotImplementedError

    def resolve_platform_availability(self, lib: GameLibrary) -> None:
        """Flag games that cannot run on this host.

        For each game, :meth:`platforms_runnable` returns the platform
        variants that have an emulator installed.  When a collection reports
        platform data and *none* of the variants is runnable, the game is
        marked unavailable: ``no_emulator_note`` is set and ``emulator``
        blanked so the UI disables download/play.

        No-op by default — collections without per-game platform metadata
        return ``[]`` from ``platforms_runnable`` and are left untouched.
        """
        for game in lib.games:
            runnable = self.platforms_runnable(game)
            if not runnable:
                continue  # no per-game platform data → leave as-is
            # A platform is runnable when it maps to an installed interpreter.
            if not any(self._interpreter_for(p) for p in runnable):
                game.no_emulator_note = (
                    "No native emulator available on macOS for this title"
                )
                game.emulator = ""

    def _interpreter_for(self, platform: str) -> str:
        """Map a platform variant to an installed interpreter name, or ''."""
        del platform  # noqa: ARG002
        return ""

    def platforms_runnable(self, game) -> list[str]:
        """Return the game's platform variants (lowercased).

        Default: ``[]`` — no per-game platform metadata, so availability is
        undetermined and :meth:`resolve_platform_availability` leaves the
        game untouched.  Collections with per-game platform data (eXoIF)
        override this.
        """
        del game  # noqa: ARG002
        return []

    def build_launch_argv(
        self,
        root: str,
        game,
        emulators: dict[str, str],
        variant: str = "",
        launch_variant=None,
        **kwargs,
    ) -> tuple[list[str] | None, str]:
        """Return (argv, error). argv is None + error msg on failure."""
        raise NotImplementedError

    def launch_cwd(self, root: str) -> str:
        """
        Return the working directory to use when launching a game.

        DOSBox conf files use paths relative to the inner eXo/ directory
        (e.g. ``mount c ./eXoDOS/<gamedir>``), so we must run dosbox-staging
        from that directory, not from the collection root itself.
        ScummVM and GSplus are invoked with absolute paths so CWD is arbitrary;
        using eXo/ is consistent and safe.
        """
        exo_dir = os.path.join(root, "eXo")
        return exo_dir if os.path.isdir(exo_dir) else root

    def scummvm_variants(self, root: str, game) -> list[str]:
        """
        Return the available platform variant subdirectory names for a ScummVM game.

        Returns ``[]`` for non-ScummVM collections, single-path games (double-nested
        or flat), or when the game data directory is missing.  When multiple variants
        exist the list is ordered Windows-first, then alphabetically — matching the
        default Windows preference of the eXo ScummVM collection.
        """
        if self.config.id != "exoscummvm":
            return []
        gamename = game.game_dir
        if not gamename:
            return []
        game_data_dir = os.path.join(self.config.abs_game_data(root), gamename)
        if not os.path.isdir(game_data_dir):
            return []
        # Double-nested layout → only one real path, nothing to choose.
        inner = os.path.join(game_data_dir, gamename)
        if os.path.isdir(inner):
            return []
        subdirs = _list_subdirs(game_data_dir)
        if len(subdirs) <= 1:
            return []
        windows = [d for d in subdirs if "windows" in d.lower()]
        others  = [d for d in subdirs if "windows" not in d.lower()]
        return windows + others

    def dreamm_variants(self, root: str, game) -> list[str]:
        """
        Return the launchable variant subdirectory names for a DREAMM game.

        Default: ``[]`` (non-eXoDREAMM collections).  eXoDREAMM overrides
        this — see :meth:`exodreamm.eXoDREAMM.dreamm_variants`.
        """
        del root, game  # noqa: ARG002 — per-collection hook signature
        return []

    # ── lite layer (called by torrent.py / LiteDownloadTask) ─────────────────

    def is_lite_file(self, parts: list[str]) -> bool:
        """
        Return True if this torrent entry belongs to the Lite download subset.

        Only evaluates torrent-level paths (e.g. ``Content/IFBooks.zip``).
        Has no visibility into the contents of ZIP files.

        The default implementation uses the generic rule (eXoDOS, eXoWin3x,
        eXoScummVM, eXoAppleIIGS).  Collections with per-collection
        ``Content/`` exclusions override ``_LITE_EXCLUDE_DIRS`` /
        ``_LITE_EXCLUDE_FILES`` and call
        :func:`core.torrent.default_is_lite` with those sets.
        """
        return default_is_lite(parts)

    # ── content setup (called by Launcher / window.py) ────────────────────────

    def needs_content_setup(self, root: str) -> bool:
        """
        Return True when Content/*.zip files are present but the primary XML
        has not yet been extracted — i.e., the collection needs to be set up.
        """
        content_dir = os.path.join(root, "Content")
        if not os.path.isdir(content_dir):
            return False
        has_meta_zip = any(
            (f.startswith("XO") or f.startswith("!")) and f.endswith(".zip")
            for f in os.listdir(content_dir)
        )
        if not has_meta_zip:
            return False
        # Check whether the xml/ directory already has content
        xml_dir = os.path.join(root, "xml")
        if os.path.isdir(xml_dir) and any(os.scandir(xml_dir)):
            return False
        # Also accept Data/Platforms/ as evidence of a prior extraction
        return not os.path.isdir(os.path.join(root, "Data", "Platforms"))
