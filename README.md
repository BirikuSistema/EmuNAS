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
- **Non-blocking Boot (`systemd.automount`):** Your ROMs are mounted on demand in both **Game Mode** and **Desktop Mode**. If your NAS is turned off or you take your handheld away from home, your device still boots cleanly without hanging.
- **SteamOS Update Resilient:** Includes an automatic boot-time service (`nas-roms-ensure-deps.service`) and a one-click **«Repair connection»** button to reinstall `nfs-utils` / `cifs-utils` after major SteamOS updates (also supports `apt` on Debian/Ubuntu and `dnf` on Fedora).
- **100% Safe & Reversible:** Local folders are never deleted—they are safely backed up to `roms_backup_nas`, EmuDeck's `systeminfo.txt`/`metadata.txt` are preserved, and the built-in **Uninstall** button restores everything cleanly.
- **Bilingual UI (EN / ES):** Automatically matches your system language, with a 1-click toggle in the top bar.

### 🚀 Quick Start
1. Download **`EmuNAS-x86_64.AppImage`** from the [Releases](../../releases) page.
2. In SteamOS **Desktop Mode**, right-click → *Properties → Permissions → Is executable* (or double-click in Dolphin and select *Execute*).
3. On first launch, EmuNAS will automatically offer to install its GUI runtime (`PySide6`) and network client (`nfs-utils`).
4. Click **«Start guided setup»** and follow the 3 steps:
   - **Step 1:** Scan or enter your NAS IP / hostname (`nas.local`), choose **NFS** (recommended) or **SMB**. *(For NFS, remember to allow your console's IP in your NAS NFS Permissions with Read/Write and Squash set to map all users to admin).*
   - **Step 2:** Pick your NAS shared folder and verify your local EmuDeck ROMs folder (internal SSD or microSD formatted in `ext4`).
   - **Step 3:** Select the console subfolders (`switch`, `ps2`, `gc`, `snes`, etc.) to sync and click **Save & Sync**.
5. Open **Steam ROM Manager** in EmuDeck or launch **ES-DE** in Game Mode—your NAS library is ready!

### 💻 Command Line & Building from Source
```bash
# CLI commands (also supported by EmuNAS-x86_64.AppImage)
./EmuNAS-x86_64.AppImage --status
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
- **Arranque sin bloqueos (`systemd.automount`):** Las carpetas se montan bajo demanda tanto en **Modo Juego** como en **Modo Escritorio**. Si el NAS está apagado o te llevas la consola de viaje, SteamOS arranca con normalidad sin quedarse colgado.
- **Protegido frente a actualizaciones de SteamOS:** Incluye un servicio de arranque y el botón **«Reparar conexión»** que reinstalan `nfs-utils` / `cifs-utils` automáticamente si una actualización grande de SteamOS los elimina.
- **100% seguro y reversible:** Nunca borra tus carpetas locales (las mueve a `roms_backup_nas`), conserva los metadatos de EmuDeck (`systeminfo.txt`/`metadata.txt`) y dispone de un botón **Desinstalar** integrado para dejar todo como estaba o borrar por completo la aplicación.

### 🚀 Guía rápida de uso
1. Descarga **`EmuNAS-x86_64.AppImage`** desde la sección [Releases](../../releases).
2. En el **Modo Escritorio** de SteamOS, haz doble clic sobre el archivo (si Dolphin pregunta, elige *Ejecutar*).
3. En el primer inicio, EmuNAS te ofrecerá instalar automáticamente su entorno gráfico (`PySide6`) y el cliente de red de SteamOS (`nfs-utils`).
4. Pulsa **«Comenzar configuración guiada»**:
   - **Paso 1:** Busca tu NAS en la red (o escribe su IP / hostname) y elige **NFS** (recomendado) o **SMB**. *(Si usas NFS, recuerda autorizar la IP de tu consola en los Permisos NFS del NAS con Lectura/Escritura y Squash: «Asignar todos los usuarios a admin»).*
   - **Paso 2:** Selecciona la carpeta compartida del NAS y comprueba la ruta local de EmuDeck (SSD interno o tarjeta microSD en `ext4`).
   - **Paso 3:** Marca las consolas que quieras sincronizar (`switch`, `ps2`, `gc`, `snes`, etc.) y pulsa **Guardar y Sincronizar**.
5. Abre **Steam ROM Manager** en EmuDeck o **ES-DE** en Modo Juego y disfruta de tu catálogo directamente desde el NAS.

> 💡 **Nota sobre routers (Eero, Asus, etc.):** Es recomendable reservar una IP fija (DHCP) para tu NAS y otra para tu consola en tu router, pero **nunca abras ni reenvíes puertos (Port Forwarding)** hacia Internet. Toda la comunicación ocurre de forma segura dentro de tu red local.

---

## 📄 License / Licencia
Released under the **[MIT License](LICENSE)**. Free to use, study, modify, and distribute.
