# ⚡ EmuNAS — NAS ROMs Mounter for EmuDeck & SteamOS

[![License: MIT](https://img.shields.io/badge/License-MIT-38bdf8.svg)](LICENSE)
[![Platform: SteamOS / Linux x86_64](https://img.shields.io/badge/Platform-SteamOS%20%7C%20Linux%20x86__64-1a9fff.svg)](#)
[![Format: AppImage](https://img.shields.io/badge/Format-.AppImage-22c55e.svg)](#)

**EmuNAS** es una aplicación gráfica de código abierto (licencia MIT) para **SteamOS** (Steam Deck, Steam Machine, HTPCs con Bazzite/ChimeraOS o cualquier distribución Linux con `systemd`) que monta tus carpetas de ROMs y BIOS almacenadas en cualquier **NAS** (mediante **NFS** o **SMB/CIFS**) y las enlaza de forma transparente en **EmuDeck / ES-DE**.

> 🌐 **Bilingual Interface:** Available in **Spanish** and **English** (switchable with 1 click inside the app).

---

## 🚀 Uso directo con `.AppImage` (Sin tocar la terminal)

1. Descarga **`EmuNAS-x86_64.AppImage`**.
2. En el **Modo Escritorio** de SteamOS, haz **doble clic** sobre `EmuNAS-x86_64.AppImage` (si Dolphin te pregunta, pulsa *Ejecutar / Execute*).
3. **Asistente de primer inicio automático:**
   - En la primera apertura, si falta la librería gráfica (`PySide6`) o el soporte de red de SteamOS (`nfs-utils` / `cifs-utils`), **saltará un cuadro de diálogo automático** para instalarlo con una barra de progreso visual y añadirá EmuNAS a tu menú de aplicaciones.
4. **Desinstalación integrada:**
   - Dentro de la propia aplicación tienes el botón **«Desinstalar»**, que te permite elegir entre:
     - *Solo desmontar el NAS y restaurar tus carpetas originales de EmuDeck*.
     - *Desinstalación completa* (restaura EmuDeck y borra además todos los datos y accesos directos de EmuNAS).

---

## ✨ Características Principales / Key Features

- **Universal (Compatible con cualquier NAS):**
  - **Synology** (DSM 6 / DSM 7), **UGREEN** (UGOS Pro), **QNAP** (QTS / QuTS hero), **TrueNAS** (SCALE / CORE), **Unraid**, **OpenMediaVault (OMV)**, **CasaOS / ZimaOS**, o cualquier servidor NFS/Samba en Linux, Windows o macOS.
  - Incluye una pestaña interactiva **«3 · Guía según tu NAS»** con los pasos exactos para cada fabricante personalizados con la IP real de tu consola.
- **Descubrimiento y Negociación Inteligente:**
  - Escáner de red local integrado (puertos NFS `2049` y SMB `445`) con soporte tanto para direcciones **IPv4** como **hostnames** (`synology.local`, `truenas.local`, etc.).
  - Negociación automática de versión NFS (`v4.2`, `v4.1`, `v4`, `v3` con `nolock`) y resolución automática de rutas físicas (`/volume1/...`, `/export/...`, `/share/...`) frente a raíces virtuales NFSv4 (`/`).
- **Montaje `systemd` No Bloqueante (`.mount` + `.automount`):**
  - Tus juegos están disponibles automáticamente al encender la consola (directamente en *Game Mode* sin pasar por el modo escritorio).
  - Si el NAS está apagado o te llevas tu consola fuera de casa, **el arranque de SteamOS no se bloquea ni se cuelga**.
- **Auto-Reparación tras actualizaciones de SteamOS:**
  - Incluye un servicio `systemd` de arranque (`nas-roms-ensure-deps.service`) y un botón **«🛠 Reparar»** que reinstalan automáticamente `nfs-utils` y `cifs-utils` si una actualización grande de SteamOS restaura la partición raíz.
- **100% Seguro (Cero pérdida de datos):**
  - Nunca borra tus carpetas locales (`rm -rf` jamás se utiliza). Si tenías carpetas o ROMs locales, se respaldan en `roms_backup_nas`, se conservan los ficheros `systeminfo.txt` / `metadata.txt` de EmuDeck, y al desinstalar todo vuelve a su estado original.

---

## 🛠 Compilar el `.AppImage` desde el código fuente

Si quieres compilar `EmuNAS-x86_64.AppImage` tú mismo (funciona tanto en Linux como en macOS gracias a la compilación cruzada de Go):

```bash
bash build-appimage.sh
```

También incluye un flujo de trabajo de **GitHub Actions** ([`.github/workflows/release.yml`](.github/workflows/release.yml)) que compila y publica automáticamente el archivo `EmuNAS-x86_64.AppImage` en cada versión (*Release*).

---

## 💻 Uso por Línea de Comandos (CLI)

El propio `.AppImage` también admite parámetros desde terminal o SSH:

```bash
./EmuNAS-x86_64.AppImage --status
./EmuNAS-x86_64.AppImage --repair
./EmuNAS-x86_64.AppImage --apply
./EmuNAS-x86_64.AppImage --uninstall
```

---

## 📄 Licencia / License

Distribuido bajo la licencia **MIT**. Libre para usar, estudiar, modificar y redistribuir sin restricciones. Consulta el archivo [LICENSE](LICENSE) para más detalles.
