# eXoGUI — Documentation

Technical documentation for the eXoGUI codebase. The top-level
[README](../README.md) is the user guide (installation, usage, settings);
this directory explains **how the app works internally**.

## Reading order

Start with [architecture.md](architecture.md), then follow your interest:

| Document | Covers |
|----------|--------|
| [architecture.md](architecture.md) | The big picture: three layers, the two central objects (`GameLibrary`, `Launcher`), end-to-end data & control flow, threading model, persistence, cross-cutting concerns. **Read this first.** |
| [modules.md](modules.md) | A file-by-file reference of every `core/` and `gui/` module and its role. |
| [collections.md](collections.md) | The `Collection` ABC: behavior hooks, the per-collection matrix, shared launch helpers, and the eXoIF interpreter-dispatch example. |
| [launcher.md](launcher.md) | The `Launcher` orchestrator: public API, signal carriers, launch flow, install/uninstall tasks, cancellation, and threading notes. |
| [lite-mode.md](lite-mode.md) | Lite metadata download, per-game acquisition (`FetchTask`), torrent/aria2c selection, and `SetupTask`. |

## Related

- [`../README.md`](../README.md) — user guide (install, usage, settings, themes, emulator setup).
- [`themes/README.md`](../themes/README.md) — custom theme authoring guide.
