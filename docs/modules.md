# Module Reference

A file-by-file tour of `core/` and `gui/`. Use
[architecture.md](architecture.md) for the big picture and
[collections.md](collections.md) / [launcher.md](launcher.md) for the two
deepest subsystems.

> Note: files beginning with `._` and the `old/` directory are macOS
> AppleDouble metadata / legacy artifacts and are not part of the running app.

---

## Entry point

| File | Role |
|------|------|
| `main.py` | Only entry point. `find_project_root()` resolves the collection root (CLI arg → `EXODOS_ROOT` → auto-detect). Applies the platform workarounds (process/app name, macOS menu rename, Linux PipeWire audio), installs a Qt message handler gated behind `--debug`, handles `--reset-pin`, creates the `QApplication`, and shows `MainWindow`. |

---

## `core/`

### Domain model

| File | Role |
|------|------|
| `core/project.py` | **`ProjectConfig`** — frozen dataclass describing one collection's on-disk layout: `id`, `display_name`, `xml_variants`, `image_subdir`, `game_data_subdir`, `scripts_subdir`, `torrent_name`, `gamedata_content_subdir`, etc., plus path helpers (`abs_game_data`, `abs_scripts`, `xml_path`, `aria_index_path`, `torrent_path`). Defines the seven internal config constants and exposes PEP 562 module-level compat shims that re-export the `Collection` instances. |
| `core/game_library.py` | **`GameLibrary`** and **`Game`** — the in-memory model. `load()` parses the XML catalog into `Game` objects and delegates the collection-specific quirks to the `Collection`. Also defines `Extra` (a media/document/audio/video item) and `LaunchVariant` re-exports. Resolves `game_dir`, `gamename`, `installed`, `image_paths`, `extras`, availability notes. |
| `core/as_collection.py` | `as_collection(config)` — normalizes `Collection | ProjectConfig | None` → `Collection` (default eXoDOS). The single choke point that lets the library and launcher treat every project uniformly. |

### Collections (per-collection behavior)

| File | Role |
|------|------|
| `core/collections/base.py` | **`Collection`** ABC + `LaunchVariant` dataclass + shared regexes/parsers (exception.bsh variant menu, macOS emulator map). Default implementations of every behavior hook; `__getattr__` proxies missing attributes to `self.config`. |
| `core/collections/registry.py` | Instantiates the seven collections; exposes `ALL_PROJECTS`, `get_project(id)`, `detect_project(root)`. |
| `core/collections/_dosbox.py` | **`DOSBoxMixin`** — shared `build_launch_argv` for DOSBox-based collections (eXoDOS, eXoWin3x): resolves `!dos/<game_dir>`, routes ScummVM-engine variants, builds the `dosbox-staging -conf … -nomenu -noconsole` argv, applies MT-32 override. |
| `core/collections/_shared.py` | Shared launch helpers (e.g. `_map_to_macos`). |
| `core/collections/exodos.py` | **`eXoDOS`** — `DOSBoxMixin` + `Collection`; `can_native_launch = True`. |
| `core/collections/exowin3x.py` | **`eXoWin3x`** — Windows 3.x; reuses the DOSBox path. |
| `core/collections/exoscummvm.py` | **`eXoScummVM`** — ScummVM games; `scummvm_variants()` for multi-platform games. |
| `core/collections/exowin9x.py` | **`eXoWin9x`** — Windows 9x; `is_lite_file` override. |
| `core/collections/exoappleiigs.py` | **`eXoAppleIIGS`** — Apple IIgs (openMSX/Basilisk). |
| `core/collections/exodreamm.py` | **`eXoDREAMM`** — LucasArts via DREAMM; `dreamm_variants()`. |
| `core/collections/exoif.py` | **`eXoIF`** — Interactive Fiction; `can_native_launch = True`, platform subdir → interpreter dispatch (glulxe/frotz/gargoyle/qtads/dosbox-staging). |

Full hook reference: [collections.md](collections.md).

### Launch & download orchestration

| File | Role |
|------|------|
| `core/launcher/launcher.py` | **`Launcher`** (`QObject`) — owns the `QThreadPool` and the active project's `Collection`/`ProjectConfig`/root/emulators. Public methods `launch`, `install`, `uninstall`, `fetch`, `download_lite`, `setup_collection`, `cancel_fetch`, `cancel_lite`; re-exports the four signal carriers. |
| `core/launcher/tasks.py` | `QRunnable` workers: `NativeLaunchTask`, `LaunchTask` (shell-helper fallback), `InstallTask`, `UninstallTask`. Plus the `_is_safe_zip_path` zip-slip guard. |
| `core/launcher/fetch.py` | `QRunnable` workers for acquisition: `FetchTask` (local copy → aria2c torrent, then extract), `SetupTask` (extract `Content/*.zip`), `LiteDownloadTask` (aria2c selective Lite download). aria2c progress parsing + cancel/timeout streaming helpers. |
| `core/launcher/signals.py` | Signal-carrier `QObject`s: `LaunchSignals`, `InstallSignals`, `FetchSignals`, `LiteDownloadSignals`. |
| `core/launcher/__init__.py` | Re-exports `Launcher` (and task classes) for clean imports. |

### Torrent / Lite-mode helpers

| File | Role |
|------|------|
| `core/torrent.py` | **`TorrentFile`** / **`TorrentInfo`** — bdecode a `.torrent` and select file indices. `select_lite(collection)` (which files are the Lite subset), `select_game(zip)`, `lite_size`, `total_size`. `default_is_lite(parts)` is the parameterized shared rule. |
| `core/aria_index.py` | **`GameEntry`**, `load_index`, `lookup_game`, `find_aria2c`, `build_index`, `build_aria2c_command` — parses `index.txt` and builds the aria2c selective-download argv for a single game ZIP. |

### Support

| File | Role |
|------|------|
| `core/image_cache.py` | **`ImageCache`** — async LRU `QPixmap` cache + ffmpeg video-thumbnail extraction, all off the UI thread (`_LoadWorker`, `_VideoThumbWorker`). Disk cache at `~/.cache/exogui/thumbs`. |
| `core/emulator_deps.py` | **`EmulatorSpec`**, `check_emulator`, `is_emulator_available`, `get_spec`, `specs_for_projects` — resolves where each emulator lives (Homebrew / app bundle / `$PATH`) and reports availability. |
| `core/favorites.py` | **`FavoritesStore`** — in-memory per-project favorite sets; `toggle`, `get_set`, `to_dict` (serialized by `MainWindow`). |
| `core/search_index.py` | **`SearchIndex`** — lightweight in-memory title/genre index used by the list panel's search. |
| `core/utils.py` | `augment_path_env` (normalized subprocess `PATH`), `brew_augmented_path`, `_resolve_dosbox_override`, `_iter_text_lines`. |
| `core/mt32.py` | `mt32_override_conf` — builds an MT-32 config override (ROM dir resolution) injected into DOSBox launches. |
| `core/mac_shortcuts.py` | macOS-only `disable_conflicting_shortcuts` / `restore_shortcuts` — suppress system shortcuts (Space-switch, Mission Control, etc.) during gameplay and restore on exit. No-ops on Linux. |
| `core/debug.py` | Global `DEBUG` flag + `dbg` logger. |
| `core/__init__.py` | Package marker. |

---

## `gui/`

### Main window

| File | Role |
|------|------|
| `gui/main_window/window.py` | **`MainWindow`** — the hub. Reads `QSettings`, builds the project tab bar, creates the `ImageCache`, `LoadingWidget`, per-project `_LibraryLoaderThread`, and `Launcher`. Wires **every** signal (Launcher + panels) to `_on_*` slots. Owns the menu bar (Settings, Themes, Refresh, Reset split/window, Rebuild index, Import media pack, Check deps, About) and the play/install/uninstall/cancel request handlers, including the variant-dialog decision in `_on_play_requested`. |
| `gui/main_window/loading.py` | **`LoadingWidget`** (spinner/progress overlay) and **`_LibraryLoaderThread`** (`QThread`) — loads one collection's catalog off the UI thread, emitting `loaded(lib, project_id)` / `load_error(msg, project_id)`. |
| `gui/main_window/projects.py` | **`SettingsDialog`**, **`_ProjectRow`** (per-project root / ZIP source / torrent / show-mature editors), **`_AddProjectDialog`**, **`_EmulatorConfigRow`**. Holds the relative-path persistence helpers `_to_stored_path` / `_from_stored_path` and the PIN-gated open. |

### Panels

| File | Role |
|------|------|
| `gui/game_list.py` | **`GameListPanel`** — left panel: search box, filter combos (`_HoverCombo` works around macOS popup-hover), and List / Grid / Table views backed by a `QSortFilterProxyModel`. Emits `game_selected(Game)` and `favorite_toggled(game_id)`. |
| `gui/game_detail.py` | **`GameDetailPanel`** — right panel: box art, metadata, screenshot carousel, media/extras (manual inserted first), audio auto-play. Emits `play_requested` / `install_requested` / `uninstall_requested` / `cancel_requested` / `favorite_toggled`; mirrors launch/fetch state onto its buttons (`set_fetch_phase`, `set_installing`, `set_install_done`, `set_uninstall_done`, `set_fetch_cancelled`). |

### Dialogs

| File | Role |
|------|------|
| `gui/launch_variant_dialog.py` | **`LaunchVariantDialog`** — lets the user pick among multiple launch variants (engines/confs from exception.bsh, ScummVM platform dirs, DREAMM variants). |
| `gui/emulator_check_dialog.py` | **`EmulatorCheckDialog`** — reports `check_emulator` results per emulator; opened from *Check dependencies*. |
| `gui/media_pack_dialog.py` | **`MediaPackImportDialog`** — import a media pack for one or more collections. |
| `gui/pin_dialog.py` | Parental-control PIN: `has_pin` / `set_pin` / `clear_pin`, `is_session_unlocked` / `unlock_session`, and the `PinEntryDialog` / `PinSetupDialog` widgets. |

### Presentation

| File | Role |
|------|------|
| `gui/themes.py` | Theme loader/switcher; `themes.current()` returns the active palette. 18 built-ins + custom `.json` themes from `themes/`. |
| `gui/flow_layout.py` | **`FlowLayout`** — wrapping flow layout used by the media rows. |
| `gui/app_icon.py` | `make_app_icon()` — procedurally rendered application icon. |
| `gui/main_window.py` | Compatibility shim re-exporting `MainWindow` (and `APP_NAME`, `APP_VERSION`) from `gui/main_window/window.py`. |
