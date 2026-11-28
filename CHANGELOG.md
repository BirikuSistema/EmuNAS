# Changelog

All notable changes to **EmuNAS** are documented in this file.

## [5.0.0] - 2026-11-28

### Added
- **Obsidian / SteamOS UI v5.0:** Redesigned dark theme (`#090d16` / `#0d1320` / `#121a2b`), crisp `QPainter` vector sidebar icons, compact 1-line headers without clutter, Hero Connection Card + 2×2 Bento Grid in *Espacio Emulation*, 1-line emulator rows with filter (`All | Installed`), and `SteamGridApiKeyDialog`.
- **Custom User-Added Emulators (`+ Añadir emulador`):** Register any additional emulator (e.g. Azahar 3DS, MelonDS, PPSSPP, Vita3K) via local `.AppImage`/binary, direct URL, or GitHub repo (`owner/repo`) with system extension auto-suggestions (`EXTENSION_SUGGESTIONS`), custom Steam launch args, and symlink-based save unification.
- **Universal Save Unification & Switch Profile Reconciliation:** Transactional symlink engine in `services/storage.py` covering native save dirs, heavy-storage save subdirs (`nand/user/save`, `mlc01/usr/save`, `dev_hdd0/home/00000001/savedata`), separated Dolphin `GC`/`Wii` directories, user-supplied `custom_saves_path`, automatic `flatpak override`, and automatic `profiles.dat` preservation + orphaned UUID folder reconciliation (`reconcile_switch_save_profiles()`) for **Lichii** and **Eden**.
- **Smart Steam Collections & Desktop-Mouse Emulator Shortcuts:** Reads existing static Steam collections from `cloud-storage-namespace-1.json` and merges EmuNAS games non-destructively (preserving all existing Steam games), supports per-console and per-game collection overrides, and optionally adds installed emulators as Steam shortcuts configured with Steam Input Desktop/Mouse layout (`configset_controller_neptune.vdf` / `desktop_neptune.vdf`).
- **Steam Launch Parameters:** Built-in fullscreen/batch CLI flags for all 10 emulators (`-f -g`, `-b -e`, `-batch -fullscreen`, `--no-gui`, `--fullscreen true`, `-full-screen -dvd_path`, `--fullscreen=true`) plus per-emulator editing in `EmulatorSettingsDialog` (`⚙`).
- **Configurable Sync Interval & Backup Retention:** User-configurable `saves_sync_interval_min` (`1–360` min) updating `nas-roms-saves-sync.timer` live (`update_saves_sync_timer()`) and `max_saves_backups` (`1–200`) with instant pruning (`prune_backups_to_limit()`).
- **Master Specification & Test Suite:** Added `PLAN_V5.md` and `tests/test_v5_0_suite.py` (38 passing automated tests).

### Changed
- **Single Read/Write `Emulation` Workspace:** Consolidated configuration (`schema_version = 5`) to a single always-`rw` NAS share; removed obsolete `read_only`, `dolphin_only`, `mode`, `target`, `systems`, and `sync_all_roms` options (migrating v3/v4 configs automatically).
- **Emulator Config Fixes:** Fixed `[Data%20Storage]` keys in Eden/Lichii `qt-config.ini`, `NANDRootPath` / `GCIFolderAPath` in Dolphin, `MemoryCards` / `Savestates` in PCSX2, dual XDG config patching in DuckStation/shadPS4, `vfs.yml` in RPCS3, `content_root` local mode in Xenia Canary, and `eeprom.bin` handling in xemu.

### Removed
- Removed obsolete planning/todo files (`PLAN_V4.md`, `TODO.md`) and dead v4 UI options (`Solo Lectura`, `Solo Dolphin`, `+ Añadir carpeta adicional`).

## [3.4.1] - 2026-11-18
- Full `roms/` folder sync, quick share editor, unified saves backups, EmuDeck migration detection, and Steam ROM Manager integration.
