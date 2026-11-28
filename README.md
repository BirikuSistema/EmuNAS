# EmuNAS — Autonomous Emulation & NAS Suite for SteamOS / Linux

[![Version: v5.0.0](https://img.shields.io/badge/Version-v5.0.0-3b82f6.svg)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981.svg)](LICENSE)
[![Platform: SteamOS / Linux x86_64](https://img.shields.io/badge/Platform-SteamOS%20%7C%20Linux%20x86__64-6366f1.svg)](#)
[![Format: AppImage](https://img.shields.io/badge/Download-.AppImage-60a5fa.svg)](#quick-start--inicio-rápido)

> **[English](#english) · [Español](#español)**

---

<a name="english"></a>
## 🇬🇧 English

**EmuNAS v5.0** is an autonomous, open-source emulation & network storage suite for **SteamOS** (**Steam Deck**, **Steam Machine**, Bazzite, ChimeraOS) and systemd-based Linux distributions. Built with a modern **Obsidian / SteamOS Qt6 interface**, it connects a single **Read/Write NAS `Emulation` space** (NFS or SMB), installs and configures **10 built-in emulators plus any custom user-added emulators**, unifies all savegames into `Emulation/saves/` via **transactional symlinks**, syncs saves & `.tar.gz` backups at a **user-defined interval and retention limit**, and integrates directly with **Steam** (`shortcuts.vdf`, Gaming Mode collections, SteamGridDB artwork, fullscreen launch flags, and desktop mouse Steam Input for emulator apps).

### ✨ Key Features (v5.0)

1. **Single Read/Write `Emulation` Space (Hero Card + 2×2 Bento Grid)**
   - **2-step guided wizard** with LAN discovery (`2049`/`445`), conditional SMB credentials, and choice of local workspace (`~/Emulation`, detected microSD cards under `/run/media/`, or custom path).
   - **Non-blocking `systemd.automount`** (mounts on demand without delaying boot away from home) and automatic `nfs-utils` / `cifs-utils` recovery after SteamOS updates.
   - Automatic Dolphin sidebar bookmark (`NAS · Emulation`).

2. **10 Built-in Emulators + Custom Emulators (`+ Add emulator`)**
   - Manages **Lichii** (Switch 2 — `.nup`, `.nsp`, `.xci`, `.nsz`, `.xcz`), **Eden** (Switch 1), **Dolphin** (GC / Wii), **Cemu** (Wii U), **DuckStation** (PS1), **PCSX2** (PS2), **RPCS3** (PS3), **shadPS4** (PS4), **xemu** (Xbox), and **Xenia Canary** (Xbox 360).
   - **Add any custom emulator** (e.g. Azahar 3DS, MelonDS, PPSSPP, Vita3K, Flycast, mGBA) from a local `.AppImage`/binary, direct URL, or GitHub repo (`owner/repo`) with auto-suggested ROM extensions and custom Steam launch args.
   - **Dual BIOS/Keys verification & auto-provisioning:** Creates organized `bios/` subfolders per system, extracts/links `prod.keys` & firmware in Eden, runs `--installfw` in RPCS3, and marks Lichii BIOS as optional.
   - **Hardware Profiles (`Auto` / `Deck 800p` / `PC 1080p+`):** Non-destructive config patching (`INI`, `QtINI`, `TOML`, `YAML`, `XML`) plus hybrid **Local / NAS** heavy storage (`nand`, `dev_hdd0`, `mlc01`, `games`, `xbox_hdd.qcow2`, `content`).

3. **Universal Save Unification via Transactional Symlinks**
   - Unifies save directories for both built-in emulators (including heavy-storage subpaths like `nand/user/save`, `mlc01/usr/save`, `dev_hdd0/home/00000001/savedata`, separated `GC`/`Wii` in Dolphin) and **any user-added emulator** simply by pasting or browsing its default save folder—no internal emulator path tweaks required.
   - **Switch / Switch 2 Profile Reconciliation:** Preserves `profiles.dat` across migrations and automatically merges any orphaned UUID folders under `nand/user/save/0000000000000000/` into the active profile UUID after syncs, preventing *"save directories with no attached profile"* warnings across devices.
   - Automatically grants `flatpak override --user --filesystem=<Emulation>` when a native save path lives under `~/.var/app/<app_id>/`.

4. **Native 1-Click Steam Library + Smart Collections + Desktop Mouse Apps**
   - Pure-Python binary `shortcuts.vdf` writer (creates `.emunas.bak` backups and preserves all existing Steam/non-Steam shortcuts) with exact CRC32 AppID calculation.
   - **Smart Steam Collections:** Reads existing static collections from `cloud-storage-namespace-1.json` so you can assign games (by console or individually per poster card) to an **existing Steam collection** (without touching your existing Steam games) or create a **new custom collection**.
   - **Automatic Fullscreen / Batch Launch Flags:** Every emulator injects tailored Steam `LaunchOptions` (`-f -g`, `-b -e`, `-batch -fullscreen`, `--no-gui`, `--fullscreen true`, `-full-screen -dvd_path`, `--fullscreen=true`), customizable per emulator in `⚙`.
   - **Emulators as Desktop-Mouse Steam Apps:** Optionally include installed emulators themselves in Steam with **Desktop / Mouse Steam Input** (`configset_controller_neptune.vdf` / `desktop_neptune.vdf`) so you can navigate emulator GUIs with the Steam Deck trackpad/mouse directly in Gaming Mode.
   - **SteamGridDB Artwork Cache:** Downloads portrait grids (`600×900`), wide grids, heroes, logos, and icons into `downloaded_media/steamgrid/` (shareable on the NAS).

5. **Configurable Saves Sync & Backup Retention**
   - Fast incremental sync comparing `st_size` + `st_mtime` (±2 s) without byte-by-byte network reads.
   - User-configurable **sync interval (`1–360 min`)** updating `nas-roms-saves-sync.timer` live, and **backup retention (`1–200` `.tar.gz` snapshots)** with instant pruning.

### 📁 Storage Layout (`~/Emulation` ↔ NAS)

| Folder in `Emulation/` | Physical Location | Role in EmuNAS v5.0 |
| :--- | :--- | :--- |
| `emulators/` | **Local** | `.AppImage` binaries for built-in and custom emulators |
| `roms/<system>/` | **NAS** (symlink R/W) | Full ROM library linked directly from the NAS |
| `bios/<system>/` | **NAS** (symlink) or **Local** | System BIOS, `prod.keys`, and firmware folders |
| `saves/<id>/` | **Local** + Auto-sync to **NAS** | Offline-ready unified saves synced every `X` min |
| `saves_backups/` | **Local** + Mirror on **NAS** | Latest `Y` `.tar.gz` snapshots (`1–200`) |
| `storage/<id>/` | **Local** or **NAS** | Heavy data (`nand`, `dev_hdd0`, `mlc01`, `games`, `xbox_hdd.qcow2`) with saves symlinked to `saves/<id>/` |
| `downloaded_media/` | **NAS** (symlink) or **Local** | Shared SteamGridDB artwork cache (`steamgrid/`) |

### 🚀 Quick Start
1. Download **`EmuNAS-x86_64.AppImage`** from [Releases](../../releases) (or build with `./build-appimage.sh`).
2. In SteamOS **Desktop Mode**, double-click `EmuNAS-x86_64.AppImage` and click **Connect NAS**.
3. Go to **Emulators** → install your emulators (or `+ Add emulator`) → click **⚡ Apply profiles**.
4. Go to **Steam Library** → click **Scan** → optionally **Fetch artwork** → click **🚀 Sync to Steam**.
5. Go to **Saves & Backups** to customize your sync frequency (`min`) and backup retention (`backups`).

### 💻 CLI & Development
```bash
# CLI commands
./EmuNAS-x86_64.AppImage --status
./EmuNAS-x86_64.AppImage --sync-saves
./EmuNAS-x86_64.AppImage --repair
./EmuNAS-x86_64.AppImage --apply
./EmuNAS-x86_64.AppImage --update
./EmuNAS-x86_64.AppImage --uninstall

# Run automated test suite (38 tests)
PYTHONPATH=app python3 -m pytest -v tests/

# Build standalone Linux x86_64 AppImage (on Linux or macOS)
./build-appimage.sh
```

---

<a name="español"></a>
## 🇪🇸 Español

**EmuNAS v5.0** es una suite autónoma y de código abierto para **SteamOS** (**Steam Deck**, **Steam Machine**, Bazzite, ChimeraOS) y distribuciones Linux basadas en `systemd`. Con una interfaz moderna **Obsidian / SteamOS en Qt6**, conecta un único espacio **NAS `Emulation` en lectura/escritura** (NFS o SMB), instala y configura **10 emuladores nativos más cualquier emulador personalizado**, unifica todas las partidas en `Emulation/saves/` mediante **symlinks transaccionales**, sincroniza partidas y copias `.tar.gz` con **frecuencia y retención configurables**, e integra directamente tus juegos y emuladores en **Steam** (`shortcuts.vdf`, colecciones inteligentes, carátulas de SteamGridDB, parámetros fullscreen y perfil de ratón/escritorio para emuladores).

### ✨ Características principales (v5.0)

1. **Espacio Único `Emulation` R/W (Hero Card + Cuadrícula Bento 2×2)**
   - **Asistente guiado de 2 pasos** con escaneo LAN (`2049`/`445`), campos SMB condicionales y elección de ubicación (`~/Emulation`, tarjetas microSD en `/run/media/` o ruta personalizada).
   - **Montaje bajo demanda (`systemd.automount`)** que nunca bloquea el arranque fuera de casa y reinstalación automática de `nfs-utils` / `cifs-utils` tras actualizaciones de SteamOS.
   - Marcador automático en la barra lateral de Dolphin (`NAS · Emulation`).

2. **10 Emuladores Integrados + Emuladores Personalizados (`+ Añadir emulador`)**
   - Soporte nativo para **Lichii** (Switch 2 — `.nup`, `.nsp`, `.xci`, `.nsz`, `.xcz`), **Eden** (Switch 1), **Dolphin** (GC / Wii), **Cemu** (Wii U), **DuckStation** (PS1), **PCSX2** (PS2), **RPCS3** (PS3), **shadPS4** (PS4), **xemu** (Xbox) y **Xenia Canary** (Xbox 360).
   - **Añade nuevos emuladores personalizados** (Azahar 3DS, MelonDS, PPSSPP, Vita3K, Flycast, mGBA, etc.) desde un `.AppImage`/ejecutable local, URL directa o repositorio GitHub (`owner/repo`), con autocompletado de extensiones por consola y argumentos de lanzamiento editables.
   - **Verificación dual y aprovisionamiento de BIOS/Keys:** Subcarpetas organizadas en `bios/`, extracción e instalación de `prod.keys` y firmware en Eden, instalación `--installfw` en RPCS3 y BIOS opcional en Lichii.
   - **Perfiles de hardware (`Auto` / `Deck 800p` / `PC 1080p+`):** Parcheo no destructivo (`INI`, `QtINI`, `TOML`, `YAML`, `XML`) y almacenamiento híbrido **Local / NAS** para datos pesados (`nand`, `dev_hdd0`, `mlc01`, `games`, `xbox_hdd.qcow2`, `content`).

3. **Unificación Universal de Saves por Symlinks Transaccionales**
   - Enlaza automáticamente las rutas nativas y de almacenamiento pesado (`nand/user/save`, `mlc01/usr/save`, `dev_hdd0/home/00000001/savedata`, `GC` y `Wii` separados en Dolphin) hacia `~/Emulation/saves/<id>/`.
   - En cualquier **emulador nuevo o personalizado**, basta con pegar o explorar su carpeta de guardado por defecto en `⚙` para redirigir sus partidas por symlink sin tocar la configuración interna del emulador.
   - **Reconciliación automática de perfiles Switch / Switch 2:** Conserva `profiles.dat` y fusiona automáticamente carpetas UUID huérfanas bajo `nand/user/save/0000000000000000/` dentro del perfil válido activo tras migraciones o sincronizaciones entre dispositivos.
   - Concede permisos automáticamente (`flatpak override --user --filesystem=<Emulation>`) si la ruta detectada pertenece a `~/.var/app/<app_id>/`.

4. **Biblioteca Steam Nativa, Colecciones Inteligentes y Emuladores con Ratón**
   - Escritor binario de `shortcuts.vdf` en Python puro (con backup `.emunas.bak` y cálculo exacto CRC32 de `AppID`) que respeta tus accesos directos previos.
   - **Colecciones Inteligentes de Steam:** Lee las colecciones reales ya existentes en tu cuenta (`cloud-storage-namespace-1.json`) para añadir juegos a una colección existente (sin perder tus juegos de Steam) o crear colecciones personalizadas por consola o juego a juego.
   - **Parámetros de lanzamiento Fullscreen / Batch:** Cada emulador aplica sus flags óptimos de pantalla completa y arranque directo (`-f -g`, `-b -e`, `-batch -fullscreen`, `--no-gui`, `--fullscreen true`, `-full-screen -dvd_path`, `--fullscreen=true`), editables desde `⚙`.
   - **Emuladores como apps con Steam Input de escritorio/ratón:** Opción **`Incluir emuladores (ratón / escritorio)`** para añadir los emuladores instalados a Steam aplicando automáticamente la plantilla de escritorio/ratón (`configset_controller_neptune.vdf` / `desktop_neptune.vdf`) en Gaming Mode.
   - **Caché de carátulas SteamGridDB:** Descarga portadas verticales, horizontales, héroes, logos e iconos en `downloaded_media/steamgrid/`.

5. **Frecuencia de Sincronización y Retención de Backups Configurables**
   - Sincronización incremental rápida por `st_size` + `st_mtime` (±2 s) sin lecturas byte a byte por red.
   - Selector en minutos (**`1–360 min`**) que actualiza `nas-roms-saves-sync.timer` en caliente y retención configurable (**`1–200 backups`** `.tar.gz`) con poda inmediata.

### 🚀 Guía rápida de uso
1. Descarga **`EmuNAS-x86_64.AppImage`** desde [Releases](../../releases) (o compila con `./build-appimage.sh`).
2. En el **Modo Escritorio** de SteamOS, haz doble clic en `EmuNAS-x86_64.AppImage` y pulsa **Conectar NAS**.
3. En **Emuladores**, instala los que necesites (o añade nuevos con `+ Añadir emulador`) y pulsa **⚡ Aplicar perfiles**.
4. En **Biblioteca Steam**, pulsa **Escanear**, descarga carátulas si lo deseas y pulsa **🚀 Sincronizar con Steam**.
5. En **Partidas y Backups**, ajusta cada cuántos minutos sincronizar y cuántas copias conservar.

---

## 📄 License / Licencia
Released under the **[MIT License](LICENSE)**.
