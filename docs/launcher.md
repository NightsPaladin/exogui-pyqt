# Launcher & Task System

The **`Launcher`** (`core/launcher/launcher.py`) is the only object that starts
work. It owns a `QThreadPool` and the active project's `Collection`,
`ProjectConfig`, root path, and resolved emulator commands. Every heavy
operation is a `QRunnable` task that runs off the UI thread and reports back
**only through Qt signals**.

This document covers the `Launcher` API, the signal carriers, and each task's
behavior. The Lite-mode acquisition path is covered separately in
[lite-mode.md](lite-mode.md).

---

## Signal carriers

`core/launcher/signals.py` defines four `QObject` signal carriers. Tasks hold a
reference to one and emit on it; `Launcher` re-exports all four so the GUI
connects to a single object.

| Carrier | Signals |
|---------|---------|
| `LaunchSignals` | `started(game_id)`, `finished(game_id, return_code)`, `error(game_id, message)` |
| `InstallSignals` | `progress(game_id, current, total)`, `finished(game_id, success, message)` |
| `FetchSignals` | `phase_changed(game_id, phase)`, `progress(game_id, current, total)`, `finished(game_id, success, message)`, `cancelled(game_id)` |
| `LiteDownloadSignals` | `phase(description)`, `progress(current, total)`, `finished(success, message)`, `cancelled()` |

`UninstallTask` reuses `InstallSignals` (its `finished` carries the success/
message).

---

## `Launcher` public API

| Method | Spawns | Returns | Notes |
|--------|--------|---------|-------|
| `launch(game, variant="", launch_variant=None)` | `NativeLaunchTask` or `LaunchTask` | `bool` | See "Launch flow" below. |
| `install(game)` | `InstallTask` | `bool` | Extracts a present game ZIP. |
| `uninstall(game)` | `UninstallTask` | `bool` | Removes extracted game data. |
| `fetch(game)` | `FetchTask` | `bool` | Lite-mode acquire + extract. |
| `download_lite(torrent_path)` | `LiteDownloadTask` | `bool` | aria2c selective Lite download. `False` if one is already running. |
| `setup_collection()` | `SetupTask` | `bool` | Extract `Content/*.zip` (macOS "setup"). `False` if one is already running. |
| `cancel_fetch()` | — | — | Cancels the active `FetchTask`. |
| `cancel_lite()` | — | — | Cancels the active Lite/Setup task. |
| `is_lite_downloading` (property) | — | `bool` | `True` while a Lite/Setup task is running. |

`install`/`uninstall`/`fetch` resolve the target paths from the active
`ProjectConfig` (`abs_game_data`, etc.) before constructing the task.

---

## Launch flow

```
Launcher.launch(game, variant, launch_variant)
  │
  ├─ collection.can_native_launch == True
  │     ├─ argv, err = collection.build_launch_argv(root, game, emulators, variant, launch_variant, scaling_mode)
  │     ├─ argv is None → emit launch_error; return False
  │     └─ NativeLaunchTask(game.id, argv, cwd, launch_signals, emulators) → pool.start
  │
  └─ collection.can_native_launch == False  (no built-in collection today)
        ├─ gamedir, gamename = _find_gamedir_and_name(game)
        ├─ helper = <root>/eXo/util/launch_helper.sh   (error if missing)
        └─ LaunchTask(game.id, helper, gamedir, gamename, launch_signals, emulators) → pool.start
```

`variant` is the platform subdirectory name for multi-platform ScummVM games;
`launch_variant` is a `LaunchVariant` chosen in the GUI variant dialog
(exception.bsh engine/conf or ScummVM path). The GUI decides which (if any) to
pass — see [architecture.md](architecture.md#launch).

### `NativeLaunchTask`

- Emits `started`.
- Builds the environment: `augment_path_env`, Linux `XDG_RUNTIME_DIR` fix.
- **Disables conflicting macOS shortcuts** (`core/mac_shortcuts`), runs
  `subprocess.run(argv, env, cwd, timeout=3600)`, then **restores** them in a
  `finally` block (so they always come back, even on timeout).
- Emits `finished(return_code)`, or `error` on timeout/exception.

### `LaunchTask` (shell-helper fallback)

- Same environment setup, plus exports each configured emulator as
  `EXOGUI_EMU_<FAMILY>=<command>` and a global `EXOGUI_EMU_FALLBACK_CMD` so the
  shell script can respect user overrides.
- Runs `bash <helper> <gamedir> <gamename>` (the helper `cd`s to the right
  place itself).
- Same macOS shortcut disable/restore and `finished`/`error` contract.

---

## Install / Uninstall

### `InstallTask`

1. Open the game ZIP, extract each member to `dest_dir`
   (`<root>/<game_data_subdir>`), skipping any member that would escape the
   destination (`_is_safe_zip_path` zip-slip guard). Emit `progress(i+1, total)`
   per file.
2. If a GameData extras ZIP exists (`<root>/<gamedata_content_subdir>/<name>.zip`),
   extract it to the collection root (optional — failures are swallowed).
3. Emit `finished(success, message)`.

### `UninstallTask`

- `shutil.rmtree(<root>/<game_data_subdir>/<game_dir>)`, with an `onerror`
  handler that ignores synthetic `._*` AppleDouble entries (ENOENT) on macOS.
- Emits `finished(success, message)`.

---

## Cancellation

- `FetchTask.cancel()` sets a `threading.Event` and `terminate()`s its aria2c
  subprocess; the task checks the event at each streaming checkpoint and emits
  `cancelled`.
- `LiteDownloadTask` / `SetupTask` are cancelled via `Launcher.cancel_lite()`
  and emit `cancelled`.
- The GUI's **Cancel** button calls `Launcher.cancel_fetch()` during a fetch.

---

## Task lifecycle & threading notes

- Every task sets `setAutoDelete(True)` — Qt destroys the `QRunnable` after
  `run()` returns, so no manual cleanup is needed.
- Tasks never touch the GUI directly; they only emit on their signal carrier.
  `Launcher` re-exports those signals, and `MainWindow` connects them to
  `_on_*` slots. This is the only return path from worker threads to the UI.
- Launches are capped at a 1-hour timeout; fetches stream with a 300-second
  per-line timeout plus an explicit cancel event.
