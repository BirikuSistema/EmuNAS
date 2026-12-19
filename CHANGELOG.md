# Changelog

All notable changes to **EmuNAS** are documented in this file.

## [5.1.2] - 2026-12-19

### Fixed
- **Immediate Update Detection:** Changed `_check_updates_silent()` to validate with `ttl_sec=0.0` + `ETag` (`If-None-Match`). GitHub `304 Not Modified` responses consume zero rate-limit quota while newly published releases are now detected immediately on startup instead of waiting up to 6 hours.

## [5.1.1] - 2026-12-19

### Fixed
- **System Freeze on Steam Sync / Remove:** Added `is_gaming_mode()`, `is_launched_from_steam()`, `can_safely_restart_steam()`, `prepare_steam_for_write()`, and `relaunch_steam_silent()` so Steam is never killed in Gaming Mode or when launched inside Steam (`restart_required=True`). In Desktop Mode, uses graceful `steam -shutdown` (no forced `pkill`) and automatically relaunches `steam -silent` afterwards to keep Steam Input trackpads/controls responsive.
- **Nested Modal Deadlock (`run_async`):** Fully closes and releases `ModernProgressModal` before running `on_done` callbacks or opening follow-up `QMessageBox` dialogs.
- **Top Collections Dropdown:** Converted `cb_collection` to a direct non-editable dropdown with a visible `QComboBox::down-arrow`, aggregating collections across all `userdata` accounts plus `shortcuts.vdf` tags, saved `custom_collections`, and detected systems, with an inline `+` button and `✏️ New custom collection…` action.
- **Steam Grid Performance & Selection:** Added in-memory `QPixmap` thumbnail caching, O(1) in-place card selection/inclusion updates (`set_selected` / `set_included`), incremental artwork copy (preventing `SameFileError` on symlinks), single shutdown/relaunch cycle across multiple accounts, and automatic re-inclusion when syncing explicitly selected cards.
- **Stability Tests (`tests/test_v5_1_1_steam_stability.py`):** 51 total passing tests.

## [5.1.0] - 2026-12-19

### Added
- **GitHub API Client with ETag/TTL Cache (`services/github_client.py`):** Persistent caching in `~/.config/nas-roms/github_cache.json` using `If-None-Match` (`304 Not Modified` consumes zero API quota), `GITHUB_TOKEN` support, and clear HTTP `403`/`429` rate-limit errors.
- **Persistent Steam Library Cache & Multi-Select Management:** Remembers last scan (`steam_library_cache.json`) and `last_sync` date; adds poster multi-selection, top-bar bulk collection assignment (`Apply (N)`), bulk include/exclude, `✓ Steam` badges, and `Remove from Steam` (both per-card and bulk/cleanup of `shortcuts.vdf`, `cloud-storage-namespace-1.json`, `grid/`, and controller configs).
- **SteamOS Post-Update Auto-Repair Timer:** Added `nas-roms-ensure-deps.timer` (`OnBootSec=30s`, `OnUnitActiveSec=2min`) with `RemainAfterExit=no`, network wait, stale `db.lck` cleanup, `archlinux holo jupiter` keyring population, automatic `systemctl reset-failed` / `.automount` recovery, and `--verify-links`.
- **Shared SteamGridDB API Key & Config Backup:** Atomic `config.json.bak` recovery on corrupt reads, local `0600` backup (`~/.config/nas-roms/steamgriddb_api_key`), and optional NAS sharing (`downloaded_media/steamgrid/.sgdb_key`) when `sync_media` is enabled.
- **Package Entrypoint (`app/emunas/__main__.py`):** Enables `python3 -m emunas`.
- **Regression Suite (`tests/test_v5_1_fixes.py`):** 46 total passing tests covering GitHub caching, Steam deduplication/deletion, API key recovery, Flatpak scanning, SteamOS auto-repair, and multi-machine save reconciliation.

### Fixed
- **Updater Double Request & Broken Raw Fallback:** Fixed `GITHUB_RAW_PY_URL` to point to `app/emunas/__init__.py` and only query it if the GitHub Releases API fails. Also updated `.github/workflows/release.yml` to publish `app/emunas.pyz` alongside `EmuNAS-x86_64.AppImage`.
- **Steam Shortcut Duplication:** Added case-insensitive VDF lookups, persistent `DevkitGameID` marker (`emunas:<game.id>`), `managed_appids`, and `(Exe, AppName)` matching to prevent duplicate/triplicate entries after Steam rewrites or strips `tags`.
- **Multi-Machine Save Profile Reconciliation:** Unified Switch/Switch2 `profiles.dat` under `saves/`, auto-generated valid `profiles.dat` when saves arrive before profile creation, merged/deleted orphaned UUID folders on **both** local disk and NAS (eliminating 5-min ping-pong re-downloads), and added profile reconciliation for RPCS3, shadPS4, and Xenia.
- **Audit Fixes:** Fixed `install.sh` to copy `app/emunas/` and `emunas.pyz`, Flatpak ROM launch commands in `scan_games()`, automatic save symlinking after emulator installation, sidebar NAS state preservation on language switch, backup table emulator filtering and NAS replication for manual backups, and `cb_stor` revert on heavy storage switch errors.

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
