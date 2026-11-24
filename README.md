# EmuNAS — NAS ROMs Mounter for EmuDeck & SteamOS

[![License: MIT](https://img.shields.io/badge/License-MIT-3b82f6.svg)](LICENSE)
[![Platform: SteamOS / Linux x86_64](https://img.shields.io/badge/Platform-SteamOS%20%7C%20Linux%20x86__64-10b981.svg)](#)
[![Format: AppImage](https://img.shields.io/badge/Download-.AppImage-60a5fa.svg)](#quick-start--inicio-rápido)

> **[English](#english) · [Español](#español)**

---

<a name="english"></a>
## 🇬🇧 English

**EmuNAS** is a minimalist, open-source graphical utility for **SteamOS** (Steam Deck, Steam Machine, Bazzite, ChimeraOS, and systemd-based Linux systems) that automatically mounts your **NAS** shared folders (**NFS** or **SMB/CIFS**) and seamlessly links your full **EmuDeck** / **ES-DE** `roms` library without deleting any local files.

### ✨ Why EmuNAS?
- **Zero-Terminal AppImage:** Download [`EmuNAS-x86_64.AppImage`](../../releases), double-click it in Desktop Mode, and follow the clean **2-step guided wizard** (plus a **1-screen quick editor** for already-added shares).
- **Full `roms` Folder Sync:** Automatically syncs your entire `roms` folder across all systems without having to pick consoles one by one.
- **Multi-Device EmuDeck Sync (Saves, BIOS & Media):** Link shared `bios` and `downloaded_media` folders, and keep `Emulation/saves` locally with automatic 5-minute bidirectional sync + **automatic pre-sync `.tar.gz` backups** stored in `Emulation/saves_backups` (automatically retaining the **latest 10 backups**).
- **EmuDeck Migration Aware:** Detects if you migrate your EmuDeck installation (e.g. between internal storage and SD card) and updates all links and backup paths in one click.
- **1-Click Steam ROM Manager (SRM) Integration:** Closes Steam cleanly in one click before launching SRM so shortcuts aren't overwritten, and automatically translates paths when exporting/importing SRM parsers across devices.
- **Dolphin-Only Mount Mode & Places Integration:** Connect NAS folders for Dolphin only without touching EmuDeck, with automatic shortcuts in Dolphin's **Places** sidebar (`user-places.xbel`).
- **Anti-Deletion Protection (Read-Only):** Optional Read-Only (`ro`) mount protection prevents accidental deletion of NAS ROMs.
- **Non-blocking Boot (`systemd.automount`) & SteamOS Update Resilient:** Mounts on demand without hanging boot when away from home, and automatically reinstalls `nfs-utils` / `cifs-utils` after major SteamOS updates.

### 🚀 Quick Start
1. Download **`EmuNAS-x86_64.AppImage`** from the [Releases](../../releases) page.
2. In SteamOS **Desktop Mode**, double-click the `.AppImage` and select *Execute*.
3. Click **«Set up NAS»** and follow the 2 steps:
   - **Step 1:** Scan or enter your NAS IP / hostname (`nas.local`) and choose **NFS** (recommended) or **SMB**.
   - **Step 2:** Pick your NAS shared folder, choose **Sync with EmuDeck** (full `roms` folder + optional **Saves / BIOS / Media**) or **Mount in Dolphin only**, and click **Save & Sync**.
4. Use **«Steam ROM Manager»** to add games to Steam or launch **ES-DE** in Game Mode.

### 💻 Command Line & Building from Source
```bash
# CLI commands (also supported by EmuNAS-x86_64.AppImage)
./EmuNAS-x86_64.AppImage --status
./EmuNAS-x86_64.AppImage --update
./EmuNAS-x86_64.AppImage --sync-saves
./EmuNAS-x86_64.AppImage --repair
./EmuNAS-x86_64.AppImage --apply
./EmuNAS-x86_64.AppImage --uninstall

# Or install/run directly from source
bash install.sh

# Build standalone EmuNAS-x86_64.AppImage (Linux or macOS)
bash build-appimage.sh
```

---

<a name="español"></a>
## 🇪🇸 Español

**EmuNAS** es una aplicación gráfica minimalista y de código abierto para **SteamOS** (Steam Deck, Steam Machine, Bazzite, ChimeraOS y cualquier distribución Linux con `systemd`) que monta automáticamente las carpetas de juegos de tu **NAS** (por **NFS** o **SMB/CIFS**) y sincroniza tu carpeta `roms` completa con **EmuDeck** / **ES-DE** sin borrar archivos locales.

### ✨ Características principales
- **Un único archivo `.AppImage`:** Descarga `EmuNAS-x86_64.AppImage`, haz doble clic desde el Modo Escritorio y sigue el **asistente guiado de 2 pasos** para carpetas nuevas, o usa el **editor rápido en 1 pantalla** para modificar carpetas ya añadidas.
- **Sincronización de `roms` completa:** Sincroniza toda tu carpeta `roms` de golpe sin tener que marcar consolas una a una.
- **Sincronización de Partidas, BIOS y Media (`saves` y `saves_backups`):** Enlaza `bios` y `downloaded_media`, y mantén `Emulation/saves` en local con sincronización automática cada 5 minutos y **backups previos `.tar.gz`** guardados junto a tus partidas en `Emulation/saves_backups` (conservando automáticamente los **10 últimos backups**).
- **Detección de migración de EmuDeck:** Si migras tu instalación de EmuDeck desde EmuDeck (p. ej. de memoria interna a tarjeta microSD o viceversa), EmuNAS lo detecta y actualiza las rutas y enlaces en 1 clic.
- **Integración mejorada con Steam ROM Manager (SRM):** Incluye botón para **cerrar Steam de forma segura y abrir SRM en 1 clic** (evitando que Steam sobrescriba `shortcuts.vdf`) y adapta automáticamente las rutas al exportar/importar parsers entre distintos dispositivos.
- **Modo Solo Dolphin + Barra lateral («Lugares»):** Conecta cualquier carpeta NFS/SMB sin tocar EmuDeck y añádela al panel lateral de **Dolphin**.
- **Arranque sin bloqueos (`systemd.automount`) y resistente a actualizaciones de SteamOS:** Las carpetas se montan bajo demanda y `nfs-utils` / `cifs-utils` se reinstalan automáticamente tras actualizaciones del sistema.

### 🚀 Guía rápida de uso
1. Descarga **`EmuNAS-x86_64.AppImage`** desde [Releases](../../releases) y ejecútalo con doble clic en el **Modo Escritorio** de SteamOS.
2. Pulsa **«Configurar NAS»**:
   - **Paso 1:** Busca tu NAS en la red (o escribe su IP / hostname) y elige **NFS** (recomendado) o **SMB**.
   - **Paso 2:** Selecciona la carpeta compartida del NAS, elige **Sincronizar con EmuDeck** (carpeta `roms` completa + **Partidas / BIOS / Carátulas** opcionales) o **Solo conectar en Dolphin**, y pulsa **Guardar y Sincronizar**.
3. Pulsa **«Steam ROM Manager»** para generar tus accesos directos en Steam o abre **ES-DE** en Modo Juego.

---

## 📄 License / Licencia
Released under the **[MIT License](LICENSE)**. Free to use, study, modify, and distribute.
