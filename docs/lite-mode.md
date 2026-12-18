# Lite Mode

**Lite mode** lets a user work with a collection without downloading the entire
multi-hundred-gigabyte torrent. Two distinct operations exist:

1. **Lite metadata download** — fetch *only* the XML catalog, box art, launch
   scripts, and utility files (a small subset) so the library can be browsed and
   games launched once their data is present. This is `LiteDownloadTask` /
   `SetupTask`.
2. **Per-game acquisition** — when a specific game is not on disk, fetch *just
   that game's ZIP* (and its optional GameData extras) on demand. This is
   `FetchTask`.

Both run on a `QRunnable` task in the global `QThreadPool`, report through
`LiteDownloadSignals` / `FetchSignals`, and are cancellable.

---

## Selecting the Lite subset

`core/torrent.py` bdecodes the `.torrent` into a `TorrentInfo`. Which files
count as "Lite" is decided by `TorrentInfo.select_lite(collection)`, which
delegates each file to the collection's `is_lite_file(parts)` hook:

- The **default** rule is `default_is_lite(parts)` — a shared, parameterized
  rule that keeps the catalog/metadata/images/scripts/util files and excludes
  the per-game ZIPs and media packs.
- Collections with a non-standard layout (**eXoWin9x**, **eXoDREAMM**,
  **eXoIF**) override `is_lite_file` with a derived exclusion list built from
  their real torrents (no sidecar manifests).

`TorrentInfo` also provides:

- `select_game(zip_filename)` — file indices for a single game ZIP (used by
  `FetchTask` when there is no `index.txt`).
- `lite_size(collection)` / `total_size()` — byte totals for UI display.

`core/aria_index.py` parses the companion `index.txt` into `GameEntry` objects
(a fast name → file-index lookup) and builds the aria2c argv via
`build_aria2c_command`. `find_aria2c()` locates the aria2c binary.

---

## `LiteDownloadTask` (fetch the metadata subset)

```
1. Parse torrent → info.select_lite(collection) → file indices
2. aria2c --select-file=<indices>  → temp dir
3. Extract Content/XO*Metadata.zip   → collection root   (images + XML)
4. Extract Content/!*metadata.zip    → collection root   (launch scripts)
5. Extract eXo/util/util*.zip        → <root>/eXo/util/  (emulator configs)
6. Copy    eXo/util/unzip.exe        → <root>/eXo/util/  (Windows helper)
```

Emits `phase` / `progress` / `finished` / `cancelled` on
`LiteDownloadSignals`. aria2c runs in a `tempfile.TemporaryDirectory` so partial
files never litter the project root.

**When it's offered:** on first run, adding a collection that has a torrent but
no Lite files on disk triggers the "Download Lite metadata…" path
(`MainWindow._show_no_library` → `_start_lite_download`). The menu also offers
**Re-download Lite** and **Setup**.

## `SetupTask` (extract already-present Content zips)

The programmatic equivalent of the Windows setup `.bat`, for the case where the
user already has a full torrent on disk but the metadata ZIPs are unextracted.
Three passes:

1. `Content/*.zip` → collection root (skips `LaunchBox.zip` and media packs).
2. `eXo/util/util*.zip` (and similar) → `eXo/util/` (skips `OPT*` Windows-only
   tools; defers `EXT*`).
3. `eXo/util/EXT*.zip` → `eXo/` (emulator assets — ROMs, fonts — unpacked in
   pass 2).

Shares `LiteDownloadSignals` for UI reuse.

---

## `FetchTask` (acquire one game)

Triggered by **Download & Install** on a game whose ZIP is not present
(`MainWindow._on_install_requested` → `Launcher.fetch` when `game.zip_present`
is false). Four phases:

```
Phase 1  _acquire(zip_filename, final_zip)
           ├─ 1. Local/network source: <zip_source_path>/<name>.zip
           │     → _copy_from_source (1 MiB chunks, atomic rename, byte progress)
           └─ 2. Torrent fallback: aria2c single-file select
                 file_index from index.txt (GameEntry) → else parse torrent
                 (TorrentInfo.select_game). aria2c runs in a temp dir; the
                 completed ZIP is moved into place.
Phase 2  Extract the game ZIP → extract_dir  (per-file progress, zip-slip guard)
Phase 3  Acquire GameData extras ZIP (best-effort, eXoDOS) — local copy or torrent
Phase 4  Extract the extras ZIP → collection root (optional; failures swallowed)
```

- **Source resolution** (in `Launcher.fetch`): if the user's **ZIP Source**
  points at a collection root, the code descends into `game_data_subdir` where
  the ZIPs actually live; if it points at a flat folder of ZIPs, it's used as-is.
  The GameData-extras source is resolved the same way.
- **Progress**: the torrent phase reports 0–100 %; the extract phase reports a
  file count. `FetchSignals.phase_changed` drives the detail-panel phase label;
  `progress` drives the button text (`Working… N%` vs `Extracting… N%`).
- **Cancellation**: `cancel()` sets a `threading.Event` and `terminate()`s the
  aria2c process; the task checks the event at each checkpoint and emits
  `cancelled`. The GUI **Cancel** button calls `Launcher.cancel_fetch()`.

After a successful fetch, `MainWindow._on_fetch_finished` marks the game
installed, refreshes its extras, and re-renders the detail panel.

---

## Requirements

- **aria2c** on `$PATH` (`brew install aria2c` on macOS) for any torrent-based
  path.
- The collection's `.torrent` at `eXo/util/aria/<name>.torrent` and, for fast
  per-game lookup, `eXo/util/aria/index.txt` (regenerable via
  `generate_torrent_index.py` / `aria_index.build_index`).
- An optional **ZIP Source** (local drive or NAS) is checked *before* the
  torrent and is much faster when present.
