# EmuNAS — NAS ROMs Mounter for EmuDeck & SteamOS

[![License: MIT](https://img.shields.io/badge/License-MIT-3b82f6.svg)](LICENSE)
[![Platform: SteamOS / Linux x86_64](https://img.shields.io/badge/Platform-SteamOS%20%7C%20Linux%20x86__64-10b981.svg)](#)
[![Format: AppImage](https://img.shields.io/badge/Download-.AppImage-60a5fa.svg)](#quick-start--inicio-rápido)

> **[English](#english) · [Español](#español)**

---

<a name="english"></a>
## 🇬🇧 English

**EmuNAS** is a minimalist, open-source graphical utility for **SteamOS** (Steam Deck, Steam Machine, Bazzite, ChimeraOS, and systemd-based Linux systems) that automatically mounts your **NAS** shared folders (**NFS** or **SMB/CIFS**) and seamlessly links your game libraries into **EmuDeck** / **ES-DE** without deleting any local files.

### ✨ Why EmuNAS?
- **Zero-Terminal AppImage:** Download [`EmuNAS-x86_64.AppImage`](../../releases), double-click it in Desktop Mode, and follow the clean **3-step guided wizard**.
- **Works with any NAS:** Compatible with **Synology (DSM)**, **UGREEN (UGOS)**, **QNAP (QTS)**, **TrueNAS**, **Unraid**, **OpenMediaVault**, **CasaOS**, Windows, and Linux servers.
- **Smart Auto-Detection:** Scans your local network for NAS servers, resolves NFS versions (`v4.2` → `v4.1` → `v4` → `v3` with `nolock`) and handles NFSv4 virtual roots (`/`) vs physical export paths (`/volume1/...`, `/export/...`, `/share/...`).
- **Dolphin-Only Mount Mode & Places Integration:** Want to access NAS folders in Dolphin without touching EmuDeck? Choose **«Mount folder for Dolphin only»** in Step 2 and EmuNAS will automatically add your share to Dolphin's **Places** sidebar (`user-places.xbel`).
- **Multi-Device EmuDeck Sync (Saves, BIOS & Media):** Optionally link shared `Emulation/bios` and `downloaded_media` folders, and keep `Emulation/saves` locally (working seamlessly offline) with automatic 5-minute bidirectional sync + **mandatory pre-sync `.tar.gz` and per-file backups** before any save file is modified.
- **Anti-Deletion Protection (Read-Only):** Optional Read-Only (`ro`) mount protection prevents accidental deletion of NAS ROMs from Dolphin or when uninstalling EmuDeck.
- **Non-blocking Boot (`systemd.automount`):** Your ROMs are mounted on demand in both **Game Mode** and **Desktop Mode**. If your NAS is turned off or you take your handheld away from home, your device still boots cleanly without hanging.
- **SteamOS Update Resilient:** Includes an automatic boot-time service (`nas-roms-ensure-deps.service`) and a one-click **«Repair connection»** button to reinstall `nfs-utils` / `cifs-utils` after major SteamOS updates (also supports `apt` on Debian/Ubuntu and `dnf` on Fedora).
- **100% Safe & Reversible:** Local folders are never deleted—they are safely backed up to `roms_backup_nas`, EmuDeck's `systeminfo.txt`/`metadata.txt` are preserved, and the built-in **Uninstall** button restores everything cleanly.
- **Built-in Self-Updater:** Automatically checks GitHub for new releases and lets you update both the app and `.AppImage` in 1 click (or via `--update`).
- **Bilingual UI (EN / ES):** Automatically matches your system language, with a 1-click toggle in the top bar.

### 🚀 Quick Start
1. Download **`EmuNAS-x86_64.AppImage`** from the [Releases](../../releases) page.
2. In SteamOS **Desktop Mode**, right-click → *Properties → Permissions → Is executable* (or double-click in Dolphin and select *Execute*).
3. On first launch, EmuNAS will automatically offer to install its GUI runtime (`PySide6`) and network client (`nfs-utils`).
4. Click **«Start guided setup»** and follow the guided steps:
   - **Step 1:** Scan or enter your NAS IP / hostname (`nas.local`), choose **NFS** (recommended) or **SMB**. *(For NFS, remember to allow your console's IP in your NAS NFS Permissions with Read/Write and Squash set to map all users to admin).*
   - **Step 2:** Pick your NAS shared folder, choose **Sync with EmuDeck** or **Mount folder for Dolphin only**, and optionally enable **Read-Only** protection or Dolphin's **Places** shortcut.
   - **Step 3:** *(EmuDeck mode)* Select the console subfolders (`switch`, `ps2`, `gc`, `snes`, etc.) and optional **Saves / BIOS / ES-DE Media** sync, then click **Save & Sync**.
5. Run **Steam ROM Manager** manually on each device (see below) or launch **ES-DE** in Game Mode—your NAS library is ready!

### 🎮 Manual Steam ROM Manager (SRM) Setup Across Devices
Steam keeps `shortcuts.vdf` in memory while running, so Steam shortcuts must be generated manually on each device:
1. Keep the same EmuDeck ROMs folder path on your devices when possible (e.g., `~/Emulation/roms`).
2. In Desktop Mode, **completely exit Steam** (right-click Steam tray icon → *Exit Steam*) before saving in SRM so Steam doesn't overwrite your shortcuts.
3. Open **EmuDeck → Steam ROM Manager**, click **Preview → Parse**, and click **Save to Steam**.
4. *(Optional)* Use the **«Steam ROM Manager Guide»** button in EmuNAS to export your parser config (`userConfigurations.json`) to the NAS and import it on your other devices.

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

**EmuNAS** es una aplicación gráfica minimalista y de código abierto para **SteamOS** (Steam Deck, Steam Machine, Bazzite, ChimeraOS y cualquier distribución Linux con `systemd`) que monta automáticamente las carpetas de juegos de tu **NAS** (por **NFS** o **SMB/CIFS**) y enlaza cada consola dentro de **EmuDeck** / **ES-DE** sin borrar ningún archivo local.

### ✨ Características principales
- **Un único archivo `.AppImage`:** Descarga `EmuNAS-x86_64.AppImage`, haz doble clic desde el Modo Escritorio y sigue el **asistente guiado de 3 pasos**, sin tocar la terminal.
- **Compatible con cualquier NAS:** Funciona con **UGREEN (UGOS Pro)**, **Synology (DSM)**, **QNAP (QTS)**, **TrueNAS**, **Unraid**, **OpenMediaVault**, **CasaOS** o carpetas compartidas en Windows/Linux.
- **Detección inteligente:** Escanea tu red local para encontrar tu NAS, negocia automáticamente la versión de NFS (`4.2`, `4.1`, `4` o `3` con `nolock`) y resuelve tanto rutas físicas (`/volume1/...`, `/export/...`, `/share/...`) como raíces virtuales NFSv4.
- **Modo Solo Dolphin + Barra lateral («Lugares»):** Conecta cualquier carpeta NFS/SMB sin tocar EmuDeck y añádela automáticamente al panel lateral de **Dolphin** (`user-places.xbel`).
- **Sincronización completa de EmuDeck (Partidas, BIOS y Media):** Enlaza tus carpetas compartidas de `bios` y `downloaded_media`, y mantén `Emulation/saves` en local (para jugar sin conexión) con sincronización automática cada 5 minutos y **backup previo `.tar.gz` + copias por archivo antes de sobrescribir nada**.
- **Protección Anti-Borrado (Solo Lectura):** Opción para montar tus ROMs en modo **Solo Lectura (`ro`)**, evitando borrados accidentales desde Dolphin o al desinstalar EmuDeck.
- **Arranque sin bloqueos (`systemd.automount`):** Las carpetas se montan bajo demanda tanto en **Modo Juego** como en **Modo Escritorio**. Si el NAS está apagado o te llevas la consola de viaje, SteamOS arranca con normalidad sin quedarse colgado.
- **Protegido frente a actualizaciones de SteamOS:** Incluye un servicio de arranque y el botón **«Reparar conexión»** que reinstalan `nfs-utils` / `cifs-utils` automáticamente si una actualización grande de SteamOS los elimina.
- **100% seguro y reversible:** Nunca borra tus carpetas locales (las mueve a `roms_backup_nas`), conserva los metadatos de EmuDeck (`systeminfo.txt`/`metadata.txt`) y dispone de un botón **Desinstalar** integrado para dejar todo como estaba o borrar por completo la aplicación.
- **Actualizador integrado:** Comprueba automáticamente si hay nuevas versiones en GitHub y permite actualizar la app y el `.AppImage` en 1 clic (o desde terminal con `--update`).
- **Interfaz bilingüe (ES / EN):** Se adapta automáticamente al idioma del sistema, con botón de cambio rápido en la barra superior.

### 🚀 Guía rápida de uso
1. Descarga **`EmuNAS-x86_64.AppImage`** desde la sección [Releases](../../releases).
2. En el **Modo Escritorio** de SteamOS, haz doble clic sobre el archivo (si Dolphin pregunta, elige *Ejecutar*).
3. En el primer inicio, EmuNAS te ofrecerá instalar automáticamente su entorno gráfico (`PySide6`) y el cliente de red de SteamOS (`nfs-utils`).
4. Pulsa **«Comenzar configuración guiada»**:
   - **Paso 1:** Busca tu NAS en la red (o escribe su IP / hostname) y elige **NFS** (recomendado) o **SMB**. *(Si usas NFS, recuerda autorizar la IP de tu consola en los Permisos NFS del NAS con Lectura/Escritura y Squash: «Asignar todos los usuarios a admin»).*
   - **Paso 2:** Selecciona la carpeta compartida del NAS, elige **Sincronizar con EmuDeck** o **Solo conectar carpeta en Dolphin**, y activa si quieres **Solo Lectura** o acceso directo en Dolphin.
   - **Paso 3:** *(Modo EmuDeck)* Marca las consolas (`switch`, `ps2`, `gc`, `snes`, etc.) y opcionalmente la sincronización de **Partidas / BIOS / Carátulas**, y pulsa **Guardar y Sincronizar**.
5. Configura tus accesos en **Steam ROM Manager** en cada dispositivo (ver abajo) o abre **ES-DE** en Modo Juego y disfruta de tu catálogo directamente desde el NAS.

### 🎮 Pasos manuales para Steam ROM Manager (SRM) entre varios dispositivos
Steam mantiene `shortcuts.vdf` en memoria mientras está abierto, por lo que los accesos directos deben generarse manualmente en cada dispositivo (Steam Machine, Steam Deck, etc.):
1. Usa siempre que sea posible la misma ruta local para tus ROMs (p. ej. `~/Emulation/roms`).
2. En Modo Escritorio, **cierra Steam por completo** (clic derecho en el icono de Steam → *Salir de Steam*) antes de guardar en SRM, o Steam sobrescribirá tus cambios al apagarse.
3. Abre **EmuDeck → Steam ROM Manager**, pulsa **Preview → Parse** y después **Save to Steam**.
4. *(Opcional)* Desde el botón **«Guía Steam ROM Manager»** en EmuNAS puedes exportar tus parsers (`userConfigurations.json`) al NAS e importarlos en otro dispositivo.

> 💡 **Nota sobre routers (Eero, Asus, etc.):** Es recomendable reservar una IP fija (DHCP) para tu NAS y otra para tu consola en tu router, pero **nunca abras ni reenvíes puertos (Port Forwarding)** hacia Internet. Toda la comunicación ocurre de forma segura dentro de tu red local.

---

## 📄 License / Licencia
Released under the **[MIT License](LICENSE)**. Free to use, study, modify, and distribute.
