# The Collection Model

The **`Collection`** ABC (`core/collections/base.py`) is the single place where
the seven eXo collections express their differences. It exists so that
`GameLibrary` and `Launcher` can be written **once** against a uniform
interface, with each collection overriding only the hooks that actually differ.

This document covers the ABC, the behavior hooks, and the per-collection
matrix.

---

## Anatomy of a `Collection`

Every `Collection` subclass:

1. **Embeds a `ProjectConfig`** as a class attribute (`config = _…_CONFIG`).
   The `ProjectConfig` (frozen dataclass, `core/project.py`) is the
   *path layout* for that collection — XML catalog location, image/music/video
   subdirs, game-data dir, scripts dir, torrent name, GameData-extras subdir.
   It carries **no behavior**.
2. **Overrides the behavior hooks** it cares about (see below).
3. Inherits `__getattr__` from the ABC, which proxies any attribute it does not
   define to `self.config` — so callers can use `collection.game_data_subdir`
   interchangeably with `collection.config.game_data_subdir`.

The seven instances are created in `core/collections/registry.py` and exposed as
`ALL_PROJECTS`, `get_project(id)`, and `detect_project(root)`. Module-level
compat constants (`EXODOS`, `EXOWIN3X`, …) in `core/project.py` re-export these
instances.

`as_collection()` (`core/as_collection.py`) is the normalization point: it
accepts a `Collection`, a bare `ProjectConfig`, or `None`, and always returns a
`Collection` (defaulting to eXoDOS). `GameLibrary` and `Launcher` both run their
input through it, which is what makes them collection-agnostic.

---

## Behavior hooks

The ABC defines a default implementation for each hook; a subclass overrides it
when the collection's behavior differs. Hooks are grouped by the three "quirk
layers."

### Library layer — catalog loading & availability

| Hook | Purpose |
|------|---------|
| `load_emulator_map(lib)` | Build the per-game emulator map (which emulator each game uses). |
| `load_exception_variants(lib)` | Parse `exception.bsh` / `exception.msh` files into `launch_variants` (multi-engine / multi-conf menus). |
| `parse_game(elem, lib)` | Parse one XML element into a `Game` (collection-specific field handling). |
| `resolve_installation(lib)` | Mark each game `installed` by checking the on-disk game-data dir. |
| `default_xml_mode(root, show_mature)` | Choose the XML catalog variant (e.g. adult vs. family). |
| `resolve_platform_availability(lib)` | Fill `no_emulator_note` / `compat_note` for games with no macOS-runnable interpreter. |
| `platforms_runnable(game)` | List the platform variants of a game that have a macOS build. |

### Launch layer — emulator argv

| Hook | Purpose |
|------|---------|
| `can_native_launch` | `True` → the collection builds the emulator argv in Python via `build_launch_argv`; `False` → `Launcher` falls back to `eXo/util/launch_helper.sh`. |
| `build_launch_argv(root, game, emulators, variant, launch_variant, …)` | Return `(argv, error)`. The core of native launch. |
| `launch_cwd(root)` | Working directory for the launched process. |
| `scummvm_variants(root, game)` | Platform subdirectory names for multi-platform ScummVM games (Windows-first, then alphabetical). `[]` for single-path or non-ScummVM games. |
| `dreamm_variants(root, game)` | Launchable variant subdirectories for DREAMM games. |

### Lite layer — torrent file selection

| Hook | Purpose |
|------|---------|
| `is_lite_file(parts)` | Decide whether a torrent file (path split into `parts`) is part of the **Lite** metadata subset. Default is the shared `default_is_lite` rule; collections with non-standard layouts override it. |
| `needs_content_setup(root)` | Whether the collection requires extracting `Content/*.zip` before it is usable. |

---

## Per-collection matrix

| Collection | File | `can_native_launch` | Notable overrides |
|------------|------|:---:|-------------------|
| **eXoDOS** | `exodos.py` | ✅ | `DOSBoxMixin` — DOSBox argv builder. The reference collection. |
| **eXoWin3x** | `exowin3x.py` | ✅ | `DOSBoxMixin` — reuses the DOSBox builder. |
| **eXoScummVM** | `exoscummvm.py` | ✅ | Own `build_launch_argv`; `scummvm_variants()` for multi-platform games. |
| **eXoWin9x** | `exowin9x.py` | ❌ | Falls back to `launch_helper.sh`; `is_lite_file` override (non-standard layout). |
| **eXoAppleIIGS** | `exoappleiigs.py` | ✅ | Own `build_launch_argv` (openMSX / Basilisk). |
| **eXoDREAMM** | `exodreamm.py` | ✅ | Own `build_launch_argv`; `dreamm_variants()`; `is_lite_file` override. |
| **eXoIF** | `exoif.py` | ✅ | Own `build_launch_argv` — platform subdir → interpreter dispatch. |

Six of the seven launch natively in Python; only **eXoWin9x** uses the
shell-helper fallback.

---

## Shared launch helpers

- **`DOSBoxMixin`** (`core/collections/_dosbox.py`) — supplies
  `build_launch_argv` for the DOSBox-based collections (eXoDOS, eXoWin3x). It:
  - resolves `!dos/<game_dir>`,
  - routes a `launch_variant` whose `engine == "scummvm"` to the ScummVM argv,
  - otherwise builds `dosbox-staging [-conf game.conf] [-conf global.options] -nomenu -noconsole`,
  - applies the MT-32 override conf (`core/mt32.py`).

  It lives in a mixin (not in `eXoDOS`) because `eXoWin3x` delegates to it and
  `Collection.__getattr__` would otherwise proxy missing attributes to
  `self.config`, breaking cross-collection delegation.

- **`_shared.py`** — small shared launch helpers such as `_map_to_macos`.

---

## Example: eXoIF interpreter dispatch

`eXoIF` (`core/collections/exoif.py`) is the clearest illustration of a
collection-specific launch hook. The **platform subdirectory name is the
interpreter selector**:

```
game_data/<game_dir>/
    ├── glulxe/       → glulxe  <story.ulb|blb>
    ├── winfrotz/     → frotz   <story.z5|z3|z8|dat>
    ├── gargoyle/     → gargoyle <story.g|data|scummvimg>
    ├── tads/         → qtads   <story.g>
    ├── msdos/        → dosbox-staging  (shared _dosbox_argv)
    ├── windows9x/    → dosbox-staging
    └── …             → no macOS build → no_emulator_note
```

`build_launch_argv`:
1. Picks the platform dir — the user's `variant` if given, else
   `_pick_platform_dir` (prefers by `_INTERPRETER_PRIORITY` order:
   glulxe → frotz → gargoyle → qtads → dosbox-staging).
2. For DOS dirs, delegates to `_dosbox_argv` (game `dosbox.conf`/`dosbox-x.conf`
   + global options conf).
3. Otherwise resolves the story file (`launch.file` first, then
   `_STORY_EXTS` fallbacks) and appends any `param.exo` extra args.

The XML `<Series>` "Platform: X" names are mapped through `_XML_PLATFORM2INT`
separately from the subdirectory names, since the two namespaces diverge
(e.g. "MS-DOS" in XML vs. `msdos` on disk).
