# Architecture

eXoGUI is a **PyQt6** desktop application that browses, launches, installs, and
downloads the [eXo](https://www.retro-exo.com/) family of retro game
collections on macOS and Linux. This document describes the high-level shape of
the codebase: the three layers, the major data structures, and how a request
travels from a UI click to a running emulator (and back).

For a file-by-file tour see [modules.md](modules.md). For the per-collection
behavior model see [collections.md](collections.md). For launch/install/download
internals see [launcher.md](launcher.md) and [lite-mode.md](lite-mode.md).

---

## Layers

The codebase is intentionally split into three layers with a one-way dependency
arrow (`gui` → `core`):

```
        ┌──────────────────────────────────────────────────────────┐
        │  gui/                                                     │
        │  windows, panels, dialogs, themes                        │
        │  (all user-facing widgets; emits user-intent signals)     │
        └───────────────▲──────────────────────────────────────────┘
                        │ owns / calls
        ┌───────────────┴──────────────────────────────────────────┐
        │  core/                                                    │
        │  library model, collection behavior, launch/download      │
        │  orchestration, image cache, torrent/aria2 helpers        │
        └───────────────────────────────────────────────────────────┘
```

- **`main.py`** — the only entry point. Resolves the project root, applies
  platform workarounds (process name, macOS menu, Linux audio), creates the
  `QApplication`, and shows `MainWindow`.
- **`gui/`** — everything the user sees. It never talks to the filesystem or
  subprocesses directly for the heavy work; it raises intent through Qt signals
  and reacts to status through Qt signals.
- **`core/`** — all domain logic. It is framework-light except where it must
  marshal work off the UI thread (it uses `QThreadPool` + `QRunnable`).

The single most important design decision is that **all long-running work runs
off the GUI thread** and communicates back **only through Qt signals**. This is
what keeps the UI responsive during multi-gigabyte downloads and launches.

---

## The two central objects

### `GameLibrary` (`core/game_library.py`)

The in-memory model of one collection. `GameLibrary.load()` parses the
collection's XML catalog into a list of `Game` objects and, for each game,
resolves:

- `game_dir` — the on-disk script folder (e.g. `!dos/dune2`).
- `gamename` — the launch-script stem, used to name the game's ZIP
  (`<gamename>.zip`).
- `installed` — whether the extracted game data is present on disk.
- `image_paths`, `extras` — media (box art, screenshots, manuals, videos,
  music, documents).
- `no_emulator_note` / `compat_note` — macOS availability warnings.
- `launch_variants` — multi-engine/multi-conf choices parsed from
  `exception.bsh`.

`GameLibrary` does **not** hard-code collection quirks. It delegates the
quirky bits (emulator map, exception variants, install resolution, platform
availability) to the **`Collection`** object that owns the current project.

### `Launcher` (`core/launcher/launcher.py`)

A `QObject` orchestrator that owns a `QThreadPool` and the active project's
`Collection`, `ProjectConfig`, root path, and resolved emulator commands. It is
the only object that starts `QRunnable` tasks. Its public surface:

| Method | Spawns | Purpose |
|--------|--------|---------|
| `launch(game, variant, launch_variant)` | `NativeLaunchTask` or `LaunchTask` | Run an installed game |
| `install(game)` | `InstallTask` | Extract a present game ZIP |
| `uninstall(game)` | `UninstallTask` | Remove extracted game data |
| `fetch(game)` | `FetchTask` | Acquire (copy/torrent) + extract a missing ZIP (Lite mode) |
| `download_lite(torrent_path)` | `LiteDownloadTask` | Pull the Lite metadata subset via aria2c |
| `setup_collection()` | `SetupTask` | Extract `Content/*.zip` (the macOS "setup") |
| `cancel_fetch()` / `cancel_lite()` | — | Stop the active task |

Each task emits progress/state on one of four **signal-carrier** objects
(`LaunchSignals`, `InstallSignals`, `FetchSignals`, `LiteDownloadSignals`),
which `Launcher` re-exports so the GUI connects to a single object.

---

## The `Collection` abstraction

Each of the seven eXo collections is a **`Collection`** subclass
(`core/collections/`). A `Collection` embeds a frozen **`ProjectConfig`**
(the path layout for that collection) and overrides **behavior hooks** for the
places the collections differ:

- **Library layer** — how to parse the catalog and resolve installation state.
- **Launch layer** — how to build the emulator argv (or whether to fall back to
  a shell helper).
- **Lite layer** — which torrent files count as the "Lite" metadata subset.

`core/as_collection.py` exposes `as_collection()`, which normalizes a
`Collection | ProjectConfig | None` into a `Collection` (defaulting to
eXoDOS). This is the single choke point that lets `GameLibrary` and `Launcher`
treat every project uniformly. The registry
(`core/collections/registry.py`) instantiates the seven collections and exposes
`ALL_PROJECTS`, `get_project(id)`, and `detect_project(root)`.

See [collections.md](collections.md) for the hook reference and the behavior of
each collection.

---

## End-to-end data & control flow

### Startup

```
main.py
  │  find_project_root() → collection root
  │  QApplication + icon + name
  ▼
MainWindow(root)
  │  read QSettings (exogui.ini): per-project root, ZIP source, torrent, theme
  │  build project tab bar (one tab per configured Collection)
  │  create ImageCache, LoadingWidget, per-project _LibraryLoaderThread, Launcher
  │  wire every signal (Launcher + panels)
  ▼
_on_library_loaded  (per project, as its thread finishes)
  │  populate GameListPanel
  ▼
GameDetailPanel.show_game(first game)
```

Library loading happens **per project, on a `QThread`**
(`gui/main_window/loading.py:_LibraryLoaderThread`). The main thread is free
while the catalog parses.

### Browsing

```
GameListPanel  ──game_selected(Game)──▶  MainWindow._on_game_selected
                                              │
                                              ▼
                                    GameDetailPanel.show_game(game)
```

`GameListPanel` (left) is a `QSortFilterProxyModel` over the library with
search, filter combos, and List / Grid / Table views; thumbnails come from the
shared `ImageCache`. `GameDetailPanel` (right) renders box art, metadata,
screenshots, and the media/extras sections.

### Launch

```
GameDetailPanel  ──play_requested(Game)──▶  MainWindow._on_play_requested
        │
        ├─ >1 launch_variants?        → LaunchVariantDialog → launcher.launch(game, launch_variant=…)
        ├─ >1 scummvm platform dirs?  → LaunchVariantDialog → launcher.launch(game, variant=…)
        ├─ >1 dreamm variants?        → LaunchVariantDialog → launcher.launch(game, variant=…)
        └─ else                        → launcher.launch(game)
                                              │
                                              ▼
                       Launcher.launch
                       ├─ collection.can_native_launch?
                       │    ├─ yes → collection.build_launch_argv(root, game, emulators, variant, launch_variant)
                       │    │        → NativeLaunchTask  →  subprocess.run(argv)
                       │    └─ no  → LaunchTask          →  eXo/util/launch_helper.sh
```

The variant dialogs are the only place the user picks among multiple engines /
platforms / confs; the chosen index is passed back as `launch_variant`
(exception.bsh engines + confs) or `variant` (platform subdir name).

### Install / Download (Lite mode)

```
GameDetailPanel  ──install_requested(Game)──▶  MainWindow._on_install_requested
        │
        ├─ game.zip_present?  → launcher.install(game)   → InstallTask  (extract)
        └─ else (Lite)        → launcher.fetch(game)      → FetchTask
                                                                        │
                                                                        ├─ Phase 1 _acquire:
                                                                        │    local/NAS copy, else aria2c torrent
                                                                        └─ Phase 2 extract to game data dir
```

`FetchTask` reports `fetch_phase` / `fetch_progress` / `fetch_finished` /
`fetch_cancelled`; the detail panel mirrors this on its button
(`set_fetch_phase`, `set_installing`, `set_install_done`, `set_fetch_cancelled`).
See [lite-mode.md](lite-mode.md).

### Status flow back to the UI

Every task signal is connected in `MainWindow` to an `_on_*` slot that updates
the status bar and the detail panel. There is no shared mutable state polled by
the UI — **signals are the only return path**.

---

## Threading model

| Worker | Type | Where | What it does |
|--------|------|-------|--------------|
| `_LibraryLoaderThread` | `QThread` | `gui/main_window/loading.py` | Parse one collection's catalog |
| `NativeLaunchTask` / `LaunchTask` | `QRunnable` | `core/launcher/tasks.py` | Run the emulator / shell helper |
| `InstallTask` / `UninstallTask` | `QRunnable` | `core/launcher/tasks.py` | Extract / remove game data |
| `FetchTask` | `QRunnable` | `core/launcher/fetch.py` | Acquire + extract a game ZIP |
| `LiteDownloadTask` / `SetupTask` | `QRunnable` | `core/launcher/fetch.py` | aria2c selective download / Content setup |
| `ImageCache` workers | `QRunnable` | `core/image_cache.py` | Load `QPixmap`, extract video thumbs |

All `QRunnable` tasks set `setAutoDelete(True)` and communicate via their
signal carrier. The GUI thread never blocks on disk I/O or subprocess waits.

---

## Persistence

- **`QSettings`** (`exogui.ini`, INI format) stores per-project roots, ZIP
  sources, torrent paths, theme, window size/splitter, and the parental PIN.
  Paths are stored **relative to the app directory** (`_to_stored_path` /
  `_from_stored_path` in `gui/main_window/projects.py`) so settings remain valid
  across drive remounts.
- **`FavoritesStore`** (`core/favorites.py`) is an in-memory set, serialized by
  `MainWindow` into `QSettings`.
- **`~/.cache/exogui/thumbs`** — disk cache for ffmpeg-extracted video
  thumbnails.

---

## Cross-cutting concerns

- **macOS shortcut suppression** (`core/mac_shortcuts.py`) — during a launch the
  app disables conflicting system shortcuts (Space-switch, Mission Control, etc.)
  and restores them on exit.
- **PATH augmentation** (`core/utils.py:augment_path_env`) — every subprocess
  gets a normalized `PATH` (Homebrew prefixes, etc.).
- **Emulator detection** (`core/emulator_deps.py`) — resolves where each
  emulator lives (Homebrew, app bundle, `$PATH`) and reports availability.
- **MT-32 override** (`core/mt32.py`) — injects an MT-32 config override into
  DOSBox launches.
- **Debug logging** (`core/debug.py`) — a global `DEBUG` flag + `dbg` logger;
  `--debug` on the CLI enables it and re-routes Qt's message handler to stderr.
