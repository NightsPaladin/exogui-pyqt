"""MT-32 music enablement for DOSBox-staging launches.

eXoDOS per-game configs (``dosbox_linux.conf`` / ``dosbox.conf``) are written
for the original DOSBox-X / early-staging schema.  On a modern
**DOSBox-staging 0.82.x** build two things break MT-32 music even though the
game's Sound Blaster SFX still play:

1. The per-game ``romdir`` (``mt32.romdir=./mt32`` or ``[mt32]`` +
   ``romdir=./mt32``) is *relative* and is resolved against the emulator's CWD.
   The GUI already sets CWD to the collection's ``eXo/`` dir so the path
   usually resolves — but 0.82 also rejects a bare ``romdir=`` line when the
   surrounding section is malformed, so the ROM dir can silently go unset.
2. The per-game ``mididevice=auto`` (or ``midiconfig=128:0``) does **not**
   auto-select the built-in MT-32 synthesiser on 0.82.  Instead it picks the
   host CoreMIDI passthrough, so no MT-32 music is rendered at all.  The
   ``[midi] mididevice`` property also cannot be addressed via ``--set`` on
   0.82 (it is a derived setting), so the only reliable way to force it is a
   config *file*.

``mt32_override_conf()`` fixes both by writing a small per-game override conf
(absolute ``romdir`` + ``mididevice=mt32``) that the launcher appends as the
*final* ``-conf`` so it wins over the per-game conf.  The override **preserves**
the game's own ``romdir`` choice (some titles pin ``./mt32/rev0`` for a
specific ROM revision) — it only makes that path absolute and forces the MT-32
device.  When a game's conf names no ``romdir`` at all, the collection default
ROM directory is used.

Only collections that launch via DOSBox-staging benefit; ScummVM (SoundFont
rasterisation, no ROMs needed) and the older 0.7x builds are unaffected.
"""

from __future__ import annotations

import os
import re
import shutil

from core.debug import dbg

# ROM files that mark a directory as a valid MT-32 ROM set.  DOSBox-staging
# identifies ROMs by checksum, so any of the control/PCM files suffice.
_ROM_MARKERS = (
    "MT32_CONTROL.ROM",
    "MT32_PCM.ROM",
    "CM32L_CONTROL.ROM",
    "CM32L_PCM.ROM",
)

# Collection-relative directories that may hold the default MT-32 ROM set.
_ROM_SEARCH_DIRS = (
    "eXo/mt32",
    "eXo/emulators/86Box/Roms/sound/mt32",
)

# Matches both romdir spellings found across the eXoDOS collection:
#   mt32.romdir=./mt32          (flat, DOSBox-X style)
#   romdir = ./mt32/rev0        (under an [mt32] section, staging style)
_RE_ROMDIR = re.compile(r"^\s*(?:mt32\.)?romdir\s*=\s*(.+?)\s*$", re.IGNORECASE)


def _parse_romdir_from_conf(game_conf: str) -> str:
    """Return the raw ``romdir`` value from *game_conf*, or ``""`` if absent.

    Handles Windows-style (``.\\mt32``) and Unix-style (``./mt32``) relative
    paths as well as absolute paths.  Returns the first occurrence; the eXoDOS
    confs use it at most once.
    """
    try:
        with open(game_conf, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _RE_ROMDIR.match(line)
                if m:
                    return m.group(1).strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _has_roms(directory: str) -> bool:
    """True if *directory* exists and contains at least one MT-32 ROM file."""
    if not os.path.isdir(directory):
        return False
    return any(os.path.isfile(os.path.join(directory, name)) for name in _ROM_MARKERS)


def _default_rom_dir(root: str) -> str:
    """Return the collection's default MT-32 ROM directory, or ``""``."""
    for rel in _ROM_SEARCH_DIRS:
        d = os.path.join(root, *rel.split("/"))
        if _has_roms(d):
            return os.path.abspath(d)
    return ""


def _app_data_dir() -> str:
    """Directory for generated files — the app root, next to exogui.ini.

    The GUI stores its user settings (exogui.ini) in the application root
    (see gui/main_window/window.py); we put the generated conf there too so it
    is visible alongside and writable in the dev/packaged layouts alike.
    This file lives two levels below the app root (core/mt32.py), so the root
    is two dirname() hops up.
    """
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _is_dosbox_staging(dosbox_cmd: str) -> bool:
    """True when *dosbox_cmd* resolves to a DOSBox-**staging** binary.

    Only staging loads MT-32 ROMs via the ``romdir``/``mididevice`` scheme
    handled here; DOSBox-X and the 0.7x builds use different (or no) MT-32
    support, so we must not inject the override conf for them.
    """
    base = os.path.basename(dosbox_cmd).lower()
    if "staging" in base:
        return True
    if base == "dosbox" or base == "dosbox-staging":
        # Bare name — assume staging (the modern default on macOS/Linux) when a
        # staging binary is actually on PATH.
        return shutil.which("dosbox-staging") is not None
    return False


def _resolve_romdir(raw: str, cwd: str, root: str) -> str:
    """Turn a game conf's raw romdir into an absolute path with ROMs present.

    Resolution order:
      1. *raw* absolute → use as-is if it has ROMs.
      2. *raw* relative → resolve against *cwd* (the emulator's CWD, ``eXo/``)
         and, if that misses, against *root* (the collection root).
      3. No usable *raw* (or it points at a ROM-less dir) → the collection
         default ROM directory.
    Returns ``""`` when no ROM set can be located.
    """
    if raw:
        if os.path.isabs(raw):
            if _has_roms(raw):
                return os.path.abspath(raw)
        else:
            # Normalise a Windows-style relative path (.\mt32, .\mt32\rev0,
            # mt32\rev0) to a clean relative path so os.path.join keeps it
            # relative to the base (a leading "/" would make join discard base).
            rel = raw.replace("\\", "/")
            if rel.startswith("./"):
                rel = rel[2:]
            elif rel.startswith("."):
                rel = rel[1:]
            rel = rel.lstrip("/")
            for base in (cwd, root):
                candidate = os.path.abspath(os.path.join(base, rel))
                if _has_roms(candidate):
                    return candidate
    return _default_rom_dir(root)


def mt32_override_conf(root: str, dosbox_cmd: str, game_conf: str, cwd: str) -> str:
    """Return the path to a DOSBox-staging override conf that enables MT-32.

    *game_conf* is the per-game DOSBox conf (its ``romdir`` is honoured so a
    title pinned to a specific ROM revision keeps it).  *cwd* is the emulator
    working directory (the collection's ``eXo/`` dir), used to resolve a
    relative romdir.

    Returns ``""`` (caller appends nothing) when *dosbox_cmd* is not a
    DOSBox-staging build or no MT-32 ROM set can be located.  Otherwise the
    conf is (re)written only when its content changes, so the steady-state cost
    is a single file read.
    """
    if not _is_dosbox_staging(dosbox_cmd):
        return ""

    raw = _parse_romdir_from_conf(game_conf)
    rom_dir = _resolve_romdir(raw, cwd, root)
    if not rom_dir:
        dbg(f"mt32: no ROM set found (raw={raw!r}); skipping MT-32 override")
        return ""

    data_dir = _app_data_dir()
    try:
        os.makedirs(data_dir, exist_ok=True)
    except OSError as exc:  # read-only HOME, etc. — degrade gracefully
        dbg(f"mt32: cannot create {data_dir}: {exc}")
        return ""

    conf_path = os.path.join(data_dir, "mt32-override.conf")
    body = (
        "# Generated by eXoGUI — enables the built-in Roland MT-32 on\n"
        "# DOSBox-staging.  Loaded as the final -conf so it overrides the\n"
        "# per-game conf's relative romdir / auto mididevice.  The romdir below\n"
        "# is the game's own choice, made absolute.\n"
        "[mt32]\n"
        "model = auto\n"
        f"romdir = {rom_dir}\n"
        "[midi]\n"
        "mididevice = mt32\n"
    )

    try:
        with open(conf_path, encoding="utf-8") as fh:
            if fh.read() == body:
                return conf_path  # already current — no rewrite
    except OSError:
        pass  # missing or unreadable — (re)write below

    try:
        with open(conf_path, "w", encoding="utf-8") as fh:
            fh.write(body)
        dbg(f"mt32: wrote override conf {conf_path} (romdir={rom_dir})")
    except OSError as exc:
        dbg(f"mt32: cannot write {conf_path}: {exc}")
        return ""
    return conf_path
