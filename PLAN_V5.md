# Plan Maestro de Arquitectura e Implementación — EmuNAS v5.0 Suite

Documento maestro unificado para **EmuNAS v5.0**, fruto de fusionar la arquitectura modular ya construida en v4.x, las correcciones validadas tras pruebas reales en **Steam Deck** y el nuevo rediseño funcional y visual de quinta generación. Sustituye de forma definitiva a los antiguos `PLAN_V4.md` y `TODO.md`.

---

## 1. Contexto y Auditoría del Estado Actual

### 1.1 Base Ya Implementada y Verificada (Se Conserva)
Los siguientes cimientos técnicos ya están implementados en `app/emunas/` y respaldados por 28 tests automatizados:
- **Arquitectura modular y binario autónomo:** Código dividido en paquete Python (`app/emunas/`), empaquetado como `emunas.pyz` embebido dentro del launcher estático en Go (`app/main.go` + `build-appimage.sh`) generando `EmuNAS-x86_64.AppImage`, con auto-actualizador OTA (`services/updater.py`) y CLI (`--status`, `--sync-saves`, `--update`, `--repair`, `--apply`, `--uninstall`).
- **Optimizaciones de red y sistema:** Sincronización incremental de partidas por metadatos (`st_size` + `st_mtime` con tolerancia de ±2 s sin lecturas byte a byte por red), snapshots `.tar.gz` (`compresslevel=6`), escaneo superficial con `os.scandir` (sin `rglob` en red), caché con TTL de `/proc/mounts` y escaneo concurrente de puertos `2049` (NFS) y `445` (SMB).
- **Asistente `SetupWizard` flexible:** Elección de dónde ubicar la carpeta local `Emulation` (`~/Emulation` por defecto, tarjetas microSD autodetectadas bajo `/run/media/` o ruta personalizada), tres modos de inicialización (`import_existing`, `backup_fresh`, `clean_fresh`) y visibilidad condicional de credenciales `Usuario SMB` / `Contraseña SMB` solo cuando el protocolo elegido es `SMB`.
- **Organización y aprovisionamiento de `bios/`:** Creación automática de subcarpetas guía (`switch/keys`, `switch/firmware`, `switch2/keys`, `switch2/firmware`, `psx`, `ps2`, `ps3`, `ps4/sys_modules`, `gc`, `wiiu`, `xbox`), verificación dual (carpeta central `bios/` + ruta nativa del emulador), extracción/instalación automática de `prod.keys` y firmware `.zip`/`.nca` en **Eden**, BIOS marcada como **opcional** en **Lichii** (solo necesaria si se emula Switch 1), e instalación asistida `--installfw` + detección `dev_flash` en **RPCS3**.
- **Gestión limpia de AppImages:** Separación estricta entre binarios gestionados en `~/Emulation/emulators/` y Flatpaks residuales del sistema (evitando falsos positivos en Dolphin o xemu), instalación desde GitHub Releases, URL directa o `.AppImage` local, lanzamiento en segundo plano (`▶ Lanzar`) y desinstalación limpia del binario (`🗑 Desinstalar`) conservando las partidas.
- **Escáner de juegos y motor binario de Steam:** Escaneo recursivo de hasta 3 niveles en `roms/` (incluyendo formato `.nup` en **Lichii**, filtrado de multipista `.bin`/`.cue` y subcarpetas `updates`/`dlc`, más títulos instalados en `RPCS3` y `shadPS4`), caché compartida de arte de SteamGridDB en `downloaded_media/steamgrid/`, vista en cuadrícula de pósters y parser/serializador en Python puro de `shortcuts.vdf` con backup `.emunas.bak` y cálculo CRC32 exacto de `AppID`.

### 1.2 Elementos Desfasados que se Eliminan en v5.0
Tras el uso real en Steam Deck, se retiran del diseño, de la configuración y de la interfaz las siguientes complejidades innecesarias:
1. **Múltiples carpetas compartidas (`+ Añadir carpeta adicional` y `mode = "folder"`):** EmuNAS pasa a gestionar **un único espacio `Emulation`** sincronizado con el NAS.
2. **Modo «Solo acceso directo en Dolphin» (`dolphin_only`):** Innecesario al no existir carpetas secundarias; el espacio único `Emulation` mantiene siempre sincronizado su marcador útil en la barra lateral de Dolphin (`user-places.xbel`) de forma transparente.
3. **Modo «Solo Lectura (RO)» (`read_only`):** Innecesario e incompatible con la escritura de partidas, backups, BIOS y caché de carátulas en el NAS; todo montaje será siempre de lectura/escritura (`rw`).
4. **Tarjetas de emuladores sobrecargadas de doble fila y catálogo cerrado:** Se sustituyen las tarjetas de 2 filas con hasta 7 controles por **filas compactas de 1 línea** con diálogo `⚙`, y se abre el catálogo para permitir **añadir nuevos emuladores personalizados (`+ Añadir emulador`)** además de los 10 incluidos.
5. **Intervalo fijo de `5 min` y límite rígido de `10`/`20` backups:** Ambos pasan a ser parámetros configurables por el usuario desde la vista *Partidas y Backups*.
6. **Agrupación rígida de colecciones en Steam:** El simple checkbox global se reemplaza por un **selector inteligente de colecciones** que lee las colecciones ya existentes en Steam y permite elegir una existente o crear una nueva personalizada (con sugerencia automática), tanto por consola/filtro como juego a juego.

---

## 2. Arquitectura General de EmuNAS v5.0

```mermaid
flowchart TD
    subgraph UI["Capa UI Qt6 — Estética Obsidian / SteamOS (app/emunas/ui/)"]
        MW["MainWindow (Sidebar 208px con Iconos Vectoriales)"]
        V1["View 1: Espacio Emulation (Hero Card + Bento Grid 2x2)"]
        V2["View 2: Emuladores (Filas 1 Línea + Añadir Emulador + Modal ⚙)"]
        V3["View 3: Biblioteca Steam (Poster Grid + Selector Colecciones Steam)"]
        V4["View 4: Partidas y Backups (Intervalo X min + Límite Y copias)"]
    end

    subgraph CORE["Núcleo de Servicios (app/emunas/services/)"]
        MNT["mounts.py — Montaje Único RW + Timer Systemd Dinámico"]
        STR["storage.py — Symlinks Transaccionales de Saves + Heavy Storage"]
        MRG["config_merger.py — Parcheador No Destructivo INI/QtINI/TOML/YAML/XML"]
        SAV["saves.py — Sync Incremental mtime+size + Rotación Dinámica N"]
        BIO["bios.py — Verificador Dual y Aprovisionador BIOS/Keys/Firmware"]
        EMM["emulator_manager.py — Gestor AppImage / GitHub / URL / Local"]
        STM["steam_vdf.py & artwork.py — VDF Binario + Cloud Collections + SteamGridDB"]
    end

    subgraph EMUS["Registro de Emuladores (app/emunas/emulators/)"]
        BIN["10 Plugins Nativos Integrados\n(Lichii, Eden, Dolphin, Cemu, DuckStation,\nPCSX2, RPCS3, shadPS4, xemu, Xenia)"]
        CUS["Emuladores Personalizados del Usuario\n(cfg['custom_emulators'] vía Symlinks)"]
        RUN["Interfaz RunnerPlugin\n(Preparada para Faugus / PC)"]
    end

    MW --> V1 & V2 & V3 & V4
    V1 --> MNT
    V2 --> EMM & MRG & STR & BIO
    V3 --> STM
    V4 --> SAV & MNT
    EMM & MRG & STR & BIO & STM --> BIN & CUS
```

### Estructura de Archivos del Proyecto

```text
EmuNAS/
├── PLAN_V5.md                           # Este documento maestro de arquitectura e implementación v5.0
├── build-appimage.sh                    # Empaqueta emunas.pyz y compila el launcher Go estático x86_64
├── app/
│   ├── main.go                          # Launcher Go que extrae/ejecuta emunas.pyz e integra .desktop
│   ├── emunas_app.py                    # Punto de entrada ligero (CLI flags + instancia única GUI)
│   └── emunas/
│       ├── __init__.py                  # VERSION = "5.0.0" y constantes de repositorio
│       ├── models.py                    # ShareConfig, EmulatorState, CustomEmulatorSpec, GameEntry, BackupEntry, AppConfig
│       ├── config.py                    # Esquema v5, migración v3/v4 -> v5, rutas Emulation y opciones RW
│       ├── i18n.py                      # Diccionarios ES/EN concisos y sin claves muertas
│       ├── system.py                    # Ejecución segura de comandos, Root/sudo, DMI Steam Deck/PC, logs
│       ├── services/
│       │   ├── network.py               # Escaneo LAN concurrente (2049/445), showmount/smbclient, probe_share
│       │   ├── mounts.py                # Unidades systemd .mount/.automount, timer dinámico de saves y enlaces Emulation
│       │   ├── dolphin_places.py        # Marcador automático NAS · Emulation en user-places.xbel
│       │   ├── storage.py               # Unificación universal de saves por symlinks transaccionales + storage híbrido
│       │   ├── saves.py                 # Sync rápido mtime+size, snapshots tar.gz y rotación configurable (1..200)
│       │   ├── bios.py                  # Verificación dual y aprovisionamiento de BIOS/Keys/Firmware
│       │   ├── emulator_manager.py      # Descarga GitHub Releases, URL directa, .AppImage local, lanzar y desinstalar
│       │   ├── config_merger.py         # Fusión no destructiva INI, QtINI, TOML, YAML, XML + aplicación de perfil
│       │   ├── steam_vdf.py             # shortcuts.vdf binario, lectura/fusión de colecciones SteamOS y CRC32 AppID
│       │   ├── artwork.py               # Escáner recursivo (10 integrados + custom) y cliente/caché SteamGridDB
│       │   └── updater.py               # Auto-actualizador OTA desde GitHub Releases
│       ├── emulators/
│       │   ├── base.py                  # RunnerPlugin, EmulatorPlugin y BiosRequirement
│       │   ├── __init__.py              # Registro combinado (10 integrados + custom_emulators) y sugerencias de extensiones
│       │   ├── switch2_lichii.py        # Lichii (Switch 2 — .nup, .nsp, .xci, .nsz, .xcz)
│       │   ├── switch_eden.py           # Eden (Switch 1)
│       │   ├── nintendo_dolphin.py      # Dolphin (GameCube / Wii)
│       │   ├── wiiu_cemu.py             # Cemu (Wii U)
│       │   ├── ps1_duckstation.py       # DuckStation (PS1)
│       │   ├── ps2_pcsx2.py             # PCSX2 (PS2)
│       │   ├── ps3_rpcs3.py             # RPCS3 (PS3)
│       │   ├── ps4_shadps4.py           # shadPS4 (PS4)
│       │   ├── xbox_xemu.py             # xemu (Xbox)
│       │   └── xbox360_xenia.py         # Xenia Canary (Xbox 360)
│       └── ui/
│           ├── theme.py                 # Paleta Obsidian, QSS global unificado e iconos vectoriales QPainter
│           ├── widgets.py               # StatusPill, ActionCard, ModernProgressModal, ShareSyncOptionsWidget, AsyncWorker
│           ├── main_window.py           # Ventana principal con Sidebar moderna, estado vivo del NAS y visor de logs
│           ├── view_nas.py              # Vista 1: Espacio Emulation único (Hero Card + Bento 2x2 + SetupWizard/Edit)
│           ├── view_emulators.py        # Vista 2: Filas compactas de 1 línea + Añadir emulador + Ajustes ⚙
│           ├── view_steam.py            # Vista 3: Poster Grid + Selector de colecciones existentes/personalizadas
│           └── view_saves.py            # Vista 4: Controles de frecuencia (min) y retención (backups) + tabla
└── tests/                               # Suite completa pytest (config, mergers, symlinks saves, steam vdf/collections, UI headless)
```

---

## 3. Modelo de Espacio Único `Emulation` y Esquema `config.json` v5

### 3.1 Mapa de Almacenamiento (`~/Emulation` o SD ↔ NAS Único en `rw`)

| Carpeta en `Emulation/` | Ubicación Física | Estrategia en EmuNAS v5.0 |
| :--- | :--- | :--- |
| `emulators/` | **Local** (siempre escribible) | Binarios `.AppImage` de los emuladores integrados y personalizados. |
| `roms/<sistema>/` | **NAS** (symlink directo `Emulation/roms -> <NAS>/roms`) | Acceso directo sin duplicar gigas en el SSD/SD. Se enlaza siempre. |
| `bios/<sistema>/` | **NAS** (symlink si activado) o **Local** | BIOS, `prod.keys` y firmwares organizados en subcarpetas por consola. |
| `saves/<id>/` | **Local** + Auto-sync al **NAS** cada `X` min | Partidas disponibles 100% offline y sincronizadas bidireccionalmente con `<NAS>/saves/<id>/`. |
| `saves_backups/` | **Local** + Espejo en **NAS** | Últimos `Y` archivos `saves_*.tar.gz` configurables por el usuario (`1–200`). |
| `storage/<id>/` | **Local** o **NAS** (configurable por emulador en `⚙`) | Datos pesados (`nand`, `dev_hdd0`, `games`, `mlc01`, `xbox_hdd.qcow2`). Su subcarpeta interna de partidas tiene siempre un **symlink** hacia `saves/<id>/`. |
| `downloaded_media/` | **NAS** (symlink si activado) o **Local** | Caché compartida `steamgrid/` (portadas verticales, horizontales, héroes, logos e iconos). |

### 3.2 Esquema `config.json` (`schema_version = 5`) y Reglas de Migración

```json
{
  "schema_version": 5,
  "nas_ip": "192.168.1.50",
  "steam_ip": "",
  "smb_user": "",
  "smb_password_saved": false,
  "roms_path": "/home/deck/Emulation/roms",
  "lang": "es",
  "hardware_profile": "",
  "saves_sync_interval_min": 5,
  "max_saves_backups": 20,
  "shares": [
    {
      "id": "emulation",
      "name": "Emulation",
      "protocol": "nfs",
      "remote": "/volume1/Emulation",
      "subdir": "roms",
      "sync_saves": true,
      "sync_bios": true,
      "sync_media": true,
      "dolphin_bookmark": true,
      "vers": "4.1",
      "saves_initialized": true
    }
  ],
  "links": [],
  "installed_units": [],
  "emulators": {
    "eden": {
      "installed": true,
      "install_mode": "appimage",
      "appimage_path": "/home/deck/Emulation/emulators/Eden.AppImage",
      "custom_url": "",
      "installed_version": "v0.0.4",
      "profile": "auto",
      "storage_location": "local",
      "custom_saves_path": ""
    }
  },
  "custom_emulators": [
    {
      "id": "azahar",
      "name": "Azahar (3DS)",
      "system": "3ds",
      "rom_extensions": [".3ds", ".cci", ".cia", ".cxi"],
      "appimage_path": "/home/deck/Emulation/emulators/Azahar.AppImage",
      "custom_url": "azahar-emu/azahar",
      "launch_args_template": "\"{rom}\"",
      "saves_native_path": "~/.local/share/azahar-emu/sdmc",
      "bios_subdir": ""
    }
  ],
  "steam": {
    "api_key": "",
    "excluded_games": [],
    "use_collections": true,
    "console_collections": {
      "Nintendo Switch 2": "Nintendo Switch 2"
    },
    "game_collections": {
      "switch2:mario_kart_world_nup": "Favoritos Deck"
    },
    "last_sync": ""
  },
  "ignored_migration_path": "",
  "last_saves_sync": ""
}
```

**Reglas de `migrate_config(raw)` (`v3.x / v4.x -> v5.0`):**
- Descarta cualquier entrada de `shares` que tuviera `dolphin_only == True`.
- Si quedaba más de un share, conserva únicamente el primero (`shares[:1]`) como el espacio único `Emulation`.
- Elimina las claves obsoletas `read_only`, `dolphin_only`, `mode`, `target`, `systems`, `sync_all_roms` y `offline_roms`, forzando montaje `rw` en `mount_options()`.
- Inicializa `saves_sync_interval_min` (por defecto `5`, rango validado `1..360`), `max_saves_backups` (por defecto `20`, rango validado `1..200`), `custom_emulators` (`[]`) y los diccionarios `steam.console_collections` / `steam.game_collections` si no existen.

---

## 4. Unificación Universal de Saves por Symlinks Transaccionales + Emuladores Nuevos

### 4.1 Diagnóstico de Fallos Previos en v4.x y Solución Raíz
En las pruebas sobre Steam Deck se detectaron tres causas por las que aplicar perfiles no unificaba las partidas en `~/Emulation/saves/`:
1. **Desconexión entre `storage/` y `saves/` (Eden, Lichii, Cemu, Xenia, RPCS3):** `apply_emulator_profile()` configuraba el emulador para usar `~/Emulation/storage/<id>/nand` (o `mlc01` / `content`), pero `link_unified_saves()` solo creaba el symlink en `~/.local/share/<id>/nand/user/save` y **no** en `~/Emulation/storage/<id>/nand/user/save`. Las partidas acababan dentro de `storage/` (que no se sincroniza con `saves/`).
2. **Secciones/claves específicas y colisión de subcarpetas:**
   - En derivados de Yuzu (**Eden** y **Lichii**), `nand_directory` y `sdmc_directory` se leen bajo la sección `[Data%20Storage]` de `qt-config.ini` (con sus correspondientes claves `\default=false`), además de las rutas de juegos bajo `[UI]` (`Paths\gamedirs\1\path\default=false`).
   - En **Dolphin**, `native_saves_relpaths` enlazaba tanto `GC` como `Wii/title` al mismo subdirectorio `saves/dolphin/GC` y faltaba `NANDRootPath` en `Dolphin.ini`.
   - En **Xenia Canary**, `content_root` apuntaba a `storage/xenia/content` incluso en modo local, dejando `saves/xenia/` vacía.
3. **Silenciado de excepciones:** `apply_emulator_profile()` capturaba `except OSError: pass`, ocultando cualquier fallo de permisos o rutas previas.

### 4.2 Algoritmo Universal por Symlinks Transaccionales (`services/storage.py`)

Este mecanismo resuelve **tanto los 10 emuladores incluidos como cualquier emulador nuevo añadido por el usuario sin necesidad de modificar la configuración interna del propio emulador**:

```mermaid
sequenceDiagram
    participant U as Usuario / Perfil EmuNAS
    participant S as storage.link_unified_saves()
    participant FS as Sistema de Archivos Local
    participant FP as Flatpak Sandbox (si aplica)

    U->>S: Ruta nativa del emulador (por defecto o pegada en Ajustes ⚙)
    S->>FS: Crear destino ~/Emulation/saves/<id>/<subpath>
    alt La carpeta nativa ya existe (no es symlink)
        S->>FS: Fusionar todos los archivos hacia ~/Emulation/saves/<id>/<subpath> (conservando el más reciente)
        S->>FS: Eliminar carpeta nativa original una vez verificada la copia
    else Es un symlink apuntando a otro sitio
        S->>FS: Desvincular symlink antiguo
    else Aún no existe (emulador recién instalado)
        S->>FS: Crear directorios padre (mkdir -p)
    end
    S->>FS: Crear symlink: <ruta_nativa> ──▶ ~/Emulation/saves/<id>/<subpath>
    opt Emulador con Heavy Storage (Eden, Lichii, Cemu, RPCS3)
        S->>FS: Fusionar y crear symlink también en storage/<id>/<heavy>/<storage_saves_relpath> ──▶ ~/Emulation/saves/<id>/<subpath>
    end
    opt La ruta nativa empieza por ~/.var/app/<app_id>/
        S->>FP: flatpak override --user --filesystem=<Emulation> <app_id>
    end
```

**Reglas adicionales de seguridad en `storage.py`:**
- **Soporte de `custom_saves_path` en cualquier emulador:** Si el usuario pega o elige una ruta en `cfg["emulators"][id]["custom_saves_path"]` (o `saves_native_path` en un emulador personalizado), `link_unified_saves()` expande `~` y aplica exactamente la misma migración + symlink transaccional hacia `~/Emulation/saves/<id>/`. El emulador sigue escribiendo en su ruta por defecto sin enterarse, y Linux redirige físicamente todo a `~/Emulation/saves/<id>/`.
- **Archivos sueltos (`eeprom.bin` en `xemu`):** Si la ruta de guardado es un archivo individual (`is_file_save`), se migra el archivo existente a `~/Emulation/saves/xemu/eeprom.bin` y se apunta `eeprom_path` en `xemu.toml`, evitando dejar symlinks colgantes a archivos aún no creados.
- **Verificación real `is_saves_unified(plugin, cfg) -> bool`:** Comprueba que los symlinks nativos (y de `heavy_storage`, si existe) existen y resuelven efectivamente dentro de `~/Emulation/saves/<id>/`, alimentando la píldora `✓ Saves unificados` en la interfaz.

### 4.3 Tabla Técnica de los 10 Emuladores Integrados (v5.0)

| ID | Emulador / Consola | Extensiones ROM | Archivo Config | Claves Críticas de Perfil y Rutas | Mapeo Symlinks Saves (`native_saves_map`) | Heavy Storage + `storage_saves_relpath` | BIOS en `bios/` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `lichii` | **Lichii** (`switch2`) | `.nup`, `.nsp`, `.xci`, `.nsz`, `.xcz` | `.config/lichii/qt-config.ini` | `[Data%20Storage]` `nand_directory`, `sdmc_directory` (`+\default=false`); `[UI]` `Paths\gamedirs\1\path` (`+\default=false`) | `(".local/share/lichii/nand/user/save", "nand/user/save")` | `nand` → `storage_saves_relpath="user/save"` | `switch2/keys/prod.keys` *(Opcional)* |
| `eden` | **Eden** (`switch`) | `.nsp`, `.xci`, `.nca`, `.nro`, `.nsz`, `.xcz` | `.config/eden/qt-config.ini` | `[Data%20Storage]` `nand_directory`, `sdmc_directory` (`+\default=false`); `[UI]` `Paths\gamedirs\1\path` (`+\default=false`) | `(".local/share/eden/nand/user/save", "nand/user/save")` | `nand` → `storage_saves_relpath="user/save"` | `switch/keys/prod.keys` *(Req)* + `switch/firmware/` *(Opt)* |
| `dolphin` | **Dolphin** (`gc`, `wii`) | `.rvz`, `.iso`, `.gcz`, `.wbfs`, `.ciso`, `.elf`, `.dol` | `.config/dolphin-emu/Dolphin.ini` | `[Core]` `GFXBackend=Vulkan`, `NANDRootPath=.../saves/dolphin/Wii`, `GCIFolderAPath=.../saves/dolphin/GC`; `[General]` `ISOPath0/1` | `(".local/share/dolphin-emu/GC", "GC")`, `(".local/share/dolphin-emu/Wii", "Wii")` | — | `gc/IPL.bin` *(Opcional)* |
| `cemu` | **Cemu** (`wiiu`) | `.wua`, `.wux`, `.wud`, `.rpx` | `.config/Cemu/settings.xml` | `<mlc_path>`, `<GamePaths><Entry>`, `<Graphic><api>1</api>` | `(".local/share/Cemu/mlc01/usr/save", "mlc01/usr/save")` | `mlc01` → `storage_saves_relpath="usr/save"` | `wiiu/keys.txt` *(Opcional)* |
| `duckstation` | **DuckStation** (`psx`) | `.chd`, `.cue`, `.pbp`, `.iso`, `.bin`, `.m3u` | `.config/duckstation/settings.ini` *(y `.local/share/duckstation/settings.ini` si existe)* | `[MemoryCards]` `Directory=.../saves/duckstation/memcards`; `[Folders]` `SaveStates`; `[BIOS]` `SearchDirectory`; `[GameList]` `RecursivePaths` | `(".local/share/duckstation/memcards", "memcards")`, `(".config/duckstation/memcards", "memcards")` | — | `psx/scph*.bin` *(Requerida)* |
| `pcsx2` | **PCSX2** (`ps2`) | `.chd`, `.iso`, `.cso`, `.gz`, `.bin` | `.config/PCSX2/inis/PCSX2.ini` | `[Folders]` `MemoryCards=.../saves/pcsx2/memcards`, `Savestates=.../saves/pcsx2/sstates`, `Bios`; `[MemoryCards]` `Slot1_Filename=Mcd001.ps2`; `[GameList]` `RecursivePaths` | `(".config/PCSX2/memcards", "memcards")`, `(".local/share/PCSX2/memcards", "memcards")` | — | `ps2/*.bin` *(Requerida)* |
| `rpcs3` | **RPCS3** (`ps3`) | `.iso`, `.pkg`, `.desktop` | `.config/rpcs3/config.yml` + `vfs.yml` | `Video: Vulkan`, `Start Games in Fullscreen Mode: true`; `vfs.yml` `/dev_hdd0/` cuando usa storage | `(".config/rpcs3/dev_hdd0/home/00000001/savedata", "savedata")` | `dev_hdd0` → `storage_saves_relpath="home/00000001/savedata"` | `ps3/PS3UPDAT.PUP` *(Requerida / `dev_flash`)* |
| `shadps4` | **shadPS4** (`ps4`) | `.pkg`, `.bin` | `.local/share/shadPS4/config.toml` *(y `.config/shadPS4/config.toml` si existe)* | `[GUI]` `installDir`, `addonInstallDir`, `saveDataPath=.../saves/shadps4/savedata`; `[General]` `Fullscreen=true` | `(".local/share/shadPS4/user/savedata", "savedata")`, `(".config/shadPS4/user/savedata", "savedata")` | `games` | `ps4/sys_modules/*.sprx` *(Requerida)* |
| `xemu` | **xemu** (`xbox`) | `.xiso`, `.iso` | `.local/share/xemu/xemu/xemu.toml` | `[sys.files]` `eeprom_path=.../saves/xemu/eeprom.bin`, `hdd_path`, `bootrom_path` | Migración de archivo `eeprom.bin` sin symlink colgante | `xbox_hdd.qcow2` *(excluido de `.tar.gz`)* | `xbox/mcpx_1.0.bin` + Flash ROM *(Req)* |
| `xenia` | **Xenia Canary** (`xbox360`) | `.iso`, `.xex`, `.zar` | `.local/share/Xenia/xenia-canary.config.toml` | `[Storage]` `content_root` → `.../saves/xenia/content` (en modo Local) o `.../storage/xenia/content` (en modo NAS con symlink de saves) | `(".local/share/Xenia/content", "content")` | `content` | — *(No requiere)* |

### 4.4 Especificación de Emuladores Personalizados (`+ Añadir emulador`)

Cualquier usuario puede añadir nuevos emuladores (ej. *Azahar 3DS*, *MelonDS*, *PPSSPP*, *Vita3K*, *Flycast*, *Ryujinx*, *mGBA*, *RetroArch*) mediante `AddCustomEmulatorDialog`:

1. **Campos del formulario:**
   - **Nombre del emulador** *(obligatorio)*: ej. `Azahar (3DS)`. Genera `id = sanitize_id(name)` evitando colisiones con los integrados.
   - **Sistema / Carpeta de ROMs** *(obligatorio)*: `QComboBox` editable con todos los sistemas de `SYSTEM_NAMES` (`3ds`, `nds`, `psp`, `psvita`, `gba`, `snes`, `n64`, `dreamcast`, `saturn`, etc.) o cualquier código nuevo. Crea automáticamente `~/Emulation/roms/<sistema>/`.
   - **Extensiones de ROM** *(obligatorio, autocompletado)*: Al seleccionar un sistema se rellena automáticamente mediante `EXTENSION_SUGGESTIONS` (ej. `3ds` → `.3ds, .cci, .cia, .cxi`; `nds` → `.nds, .zip`; `psp` → `.iso, .cso, .pbp`; `psvita` → `.vpk, .zip`; `gba` → `.gba, .zip`; `dreamcast` → `.chd, .gdi, .cdi`; `saturn` → `.chd, .cue, .iso`) y sigue siendo editable.
   - **Instalación (Binario o Descarga):** Selector para elegir un archivo `.AppImage` / ejecutable local (se copia a `~/Emulation/emulators/<Nombre>.AppImage` con `chmod +x`) **o** introducir una URL directa / repositorio GitHub (`owner/repo`).
   - **Ruta por defecto de partidas del emulador (Saves)** *(opcional pero recomendado)*: Campo de texto donde pegar la ruta nativa que usa el emulador por defecto (ej. `~/.local/share/azahar-emu/sdmc`) acompañado de botón `Explorar…` configurado para mostrar carpetas ocultas (`.local/share`, `.config`, `.var/app`). Al guardar, ejecuta `link_unified_saves()` creando el symlink hacia `~/Emulation/saves/<id>/`.
   - **Plantilla de argumentos para Steam** *(avanzado, por defecto `"{rom}"`)*: Permite personalizar flags de lanzamiento (ej. `-f "{rom}"` o `-g "{rom}"`).
2. **Integración completa en toda la suite:**
   - Aparece como una fila más en *Emuladores* (con insignia `Custom`, `▶ Lanzar`, `✓ Saves unificados` y diálogo `⚙` para editar o eliminar del catálogo).
   - Sus juegos en `roms/<sistema>/` son detectados automáticamente por `scan_games()`, descargan carátulas de SteamGridDB y se sincronizan con Steam.
   - Sus partidas en `~/Emulation/saves/<id>/` entran automáticamente en los backups `.tar.gz` y en el filtro de *Partidas y Backups*.

---

## 5. Colecciones Inteligentes en Biblioteca de Steam (`services/steam_vdf.py`)

### 5.1 Lectura de Colecciones Existentes en Steam
SteamOS (Gaming Mode y Desktop Mode moderno) almacena las colecciones del usuario en:
`~/.steam/steam/userdata/<userid>/config/cloudstorage/cloud-storage-namespace-1.json`

Cada entrada relevante del array JSON tiene la forma:
```json
[
  "user-collections.uc-8f3a12b",
  {
    "key": "user-collections.uc-8f3a12b",
    "timestamp": 1732720000,
    "value": "{\"id\":\"uc-8f3a12b\",\"name\":\"Favoritos Deck\",\"added\":[1091500, 292030],\"removed\":[]}",
    "version": "12"
  }
]
```

Se implementará `list_steam_collections(steam_config_dir: Optional[Path] = None) -> list[dict]`:
- Localiza la cuenta de Steam activa (`find_steam_userdata_configs()`).
- Filtra todas las claves `"user-collections.*"` que **no** tengan `"is_deleted": true` y cuyo JSON interno contenga `"name"` y **no** sea una colección dinámica (`"filterSpec"` ausente), devolviendo `[{"id": ..., "key": ..., "name": ..., "added": [...], "is_emunas": key.startswith("user-collections.emunas-")}]` ordenadas alfabéticamente.

### 5.2 Flujo de Selección y Fusión No Destructiva
1. **Prioridad de asignación para cada `GameEntry` incluido:**
   - Si `use_collections == False`: no se asigna colección de consola (solo etiqueta técnica `"EmuNAS"` en `shortcuts.vdf` para identificar los accesos directos gestionados).
   - Si `use_collections == True`:
     1. **Override individual del juego:** `cfg["steam"]["game_collections"].get(game.id)` (puede valer `""` / `"__none__"` si el usuario eligió explícitamente *Sin colección* para ese juego, o cualquier nombre de colección existente/nueva).
     2. **Colección asignada a su consola:** `cfg["steam"]["console_collections"].get(game.system)`.
     3. **Sugerencia automática por defecto:** `game.system` (ej. `"Nintendo Switch 2"`, `"PlayStation 2"`).
2. **Escritura segura en `cloud-storage-namespace-1.json` y `shortcuts.vdf`:**
   - Conocemos el conjunto de `emunas_appids` (todos los AppIDs sin signo de juegos gestionados por EmuNAS).
   - **Si el nombre destino coincide (case-insensitive) con una colección ya existente del usuario en Steam (ej. `"Favoritos Deck"` con `id = "uc-8f3a12b"`):**
     - Se conservan **todos** los AppIDs ajenos a EmuNAS que ya estuvieran en `"added"` (`[aid for aid in existing_added if aid not in all_emunas_appids]`).
     - Se añaden sin duplicados los `appid` de los juegos de EmuNAS asignados a esa colección.
     - Se actualiza `timestamp = int(time.time())` e incrementa `version` como entero en cadena.
   - **Si el nombre destino es una colección nueva personalizada o de consola:**
     - Se escribe bajo `user-collections.emunas-<sanitize_id(nombre)>` con `"name": nombre` y `"added": appids`.
   - **Limpieza automática:** Cualquier colección antigua `user-collections.emunas-*` que haya quedado sin juegos asignados se elimina limpiamente (o si un juego de EmuNAS se movió de una colección de usuario A a otra B, se retira su `appid` de A sin tocar los demás juegos del usuario en A).
   - En `shortcuts.vdf`, el diccionario `"tags"` del juego recibe `{"0": collection_name, "1": "EmuNAS"}` (o `{"0": "EmuNAS"}` si va sin colección).

---

## 6. Frecuencia de Sincronización y Límite de Backups Configurables

1. **Intervalo de Auto-Sync (`saves_sync_interval_min`, rango `1–360` min, defecto `5`):**
   - `saves_sync_timer_content(interval_min)` genera `/etc/systemd/system/nas-roms-saves-sync.timer` con `OnUnitActiveSec={interval_min}min`.
   - Nueva función `update_saves_sync_timer(root: Root, cfg: dict)`: escribe el archivo `.timer` actualizado y ejecuta `systemctl daemon-reload` + `systemctl restart nas-roms-saves-sync.timer` en menos de 1 segundo sin tocar los puntos de montaje del NAS.
   - Todos los indicadores de estado en *Espacio NAS* y *Partidas y Backups* leen dinámicamente `get_saves_sync_interval(cfg)` (`● Auto-sync activo (cada 15 min)`).
2. **Número Máximo de Backups (`max_saves_backups`, rango `1–200`, defecto `20`):**
   - `get_max_saves_backups(cfg)` sustituye la constante fija en `create_saves_backup()`, `create_nas_saves_backup()`, `sync_saves_for_share()`, `list_saves_backups()` y `migrate_emudeck_installation()`.
   - Nueva función `prune_backups_to_limit(cfg)`: cuando el usuario cambia el número (por ejemplo de `20` a `10`) y pulsa `Aplicar` en *Partidas y Backups*, guarda inmediatamente `config.json` (sin requerir `sudo` si el intervalo en minutos no cambió), poda los `.tar.gz` sobrantes en `~/Emulation/saves_backups/` y en `<NAS>/saves_backups/` (si está montado) y refresca la tabla al instante.

---

## 7. Especificación de la Nueva Interfaz Visual v5.0 (Obsidian / SteamOS UI)

### 7.1 Principios Visuales y Paleta (`ui/theme.py`)
- **Cero información superflua:** Se eliminan los párrafos de subtítulo bajo los títulos de las 4 vistas y se ocultan las rutas técnicas de montaje (`/home/deck/mounts/NAS/...`), dejando una cabecera limpia de una sola línea por pantalla.
- **Paleta Obsidian:**
  - Fondo ventana (`bg_root`): `#090d16`
  - Barra lateral (`bg_sidebar`): `#0d1320` (borde derecho `#1b2538`)
  - Tarjetas (`bg_card`): `#121a2b` (borde `#1e2b42`, hover `#2d4063`, radio `12px`)
  - Controles de entrada (`QLineEdit`, `QComboBox`, `QSpinBox`): `#0b101b` (borde `#24324d`, foco `#3b82f6`)
  - Botón primario (`primaryBtn`): degradado `#3b82f6 -> #2563eb`, texto blanco `#ffffff`, peso `600`.
- **Iconos vectoriales `QPainter`:** Función `render_nav_icon(kind, active)` que dibuja iconos nítidos HiDPI para las 4 secciones de la barra lateral (`nas`, `emulators`, `steam`, `saves`) sin depender de emojis desalineados ni assets externos.

### 7.2 Barra Lateral (`ui/main_window.py` — `208px`)
- **Cabecera:** Icono vectorial redondeado de EmuNAS + título `EmuNAS` + badge `v5.0`.
- **Tarjeta compacta de estado en vivo:** Punto luminoso verde/rojo/gris + IP del NAS (`192.168.1.50` o `Sin configurar`) + badge de protocolo (`NFS` / `SMB`).
- **Navegación (4 botones con icono vectorial + acento lateral azul):**
  1. `Espacio NAS`
  2. `Emuladores`
  3. `Biblioteca Steam`
  4. `Partidas y Backups`
- **Pie minimalista:** Línea de hardware detectado (`Steam Deck` / `PC`), botón de actualización OTA (visible solo si hay nueva versión en GitHub) y fila compacta con botón `Logs` + selector rápido `ES | EN`.

### 7.3 Vista 1 — `Espacio NAS` (`ui/view_nas.py`)
- **Sin configurar:** Tarjeta central limpia con icono de servidor, mensaje breve y botón principal `Conectar NAS` que abre `SetupWizard` (2 pasos, sin checkboxes de *Solo Lectura* ni *Solo Dolphin*, y con campos SMB ocultos si el protocolo es NFS).
- **Configurado (Carpeta única `Emulation`):**
  - **Cabecera:** Título `Espacio Emulation` + botones `Reparar montaje` y `Editar conexión` (el botón *«+ Añadir carpeta adicional»* desaparece por completo).
  - **Tarjeta Hero de Conexión:** Estado (`● Conectado · R/W` en verde o `○ Desconectado` en ámbar), protocolo (`NFS` / `SMB`), ruta del servidor (`192.168.1.50:/volume1/Emulation`), ruta local (`~/Emulation`) y botón discreto `Desvincular` a la derecha.
  - **Cuadrícula Bento 2×2:** 4 tarjetas equilibradas:
    1. **ROMs:** Estado `En NAS` + ruta `~/Emulation/roms` + enlace `Abrir carpeta ↗` (`xdg-open`).
    2. **Partidas (Saves):** Estado `Local + Sync Xm` (o `Solo local`) + resumen `Y backups máx.` + enlace `Configurar →` (salta a *Partidas y Backups*).
    3. **BIOS y Keys:** Estado `Compartida en NAS` (o `Solo local`) + ruta `~/Emulation/bios` + enlace `Abrir carpeta ↗`.
    4. **Carátulas (Media):** Estado `Caché en NAS` (o `Solo local`) + ruta `steamgrid/` + enlace `Ver biblioteca →` (salta a *Biblioteca Steam*).

### 7.4 Vista 2 — `Emuladores` (`ui/view_emulators.py`)
- **Cabecera:** Título `Emuladores` + filtro segmentado (`Todos (N)` | `Instalados (M)`) + botones `📂 Carpeta BIOS`, `+ Añadir emulador` y botón primario `⚡ Aplicar perfiles`.
- **Filas compactas de 1 sola línea por emulador (`~56px` de alto):**
  - `[Badge Consola]` (ancho fijo `88px`, ej. `SWITCH 2`, `PS2`, `3DS · Custom`)
  - **Nombre + subtítulo corto** (ancho fijo `165px`, ej. `Eden` / `AppImage` o extensiones `.nup, .nsp`)
  - **Píldora de Saves:** `✓ Saves unificados` (verde cuando `is_saves_unified()` es verdadero) o `○ Saves sin enlazar` (gris).
  - **Píldora de BIOS:** `✓ Keys/BIOS OK` (verde), `⚠ Falta <archivo> ↗` (ámbar **clicable** que abre directamente `~/Emulation/bios/<subdir>` en Dolphin), `BIOS opcional` (gris discreto) o vacío si no usa BIOS.
  - **Zona derecha contextual:**
    - *Si está instalado:* Selector compacto de perfil (`Auto` / `Deck 800p` / `PC 1080p+`) + botón `▶ Lanzar` + botón `⚙` (`EmulatorSettingsDialog`).
    - *Si no está instalado:* Botón `Instalar` (primario si tiene repo GitHub o URL guardada; si no, abre selector URL/archivo) + botón `⚙`.
- **Diálogo `EmulatorSettingsDialog` (`⚙`):**
  - Campo **Ruta de partidas del emulador (Saves)** con botón `Explorar…` (mostrando carpetas ocultas) + botón `Enlazar por symlink` para unificar o corregir rutas en cualquier momento.
  - Selector **Datos pesados (`nand` / `dev_hdd0` / `mlc01`...):** `En Local` vs `En NAS` (visible solo en emuladores con almacenamiento pesado).
  - Botón `Cambiar .AppImage local o URL / Repo GitHub…`.
  - Botón `Abrir carpeta BIOS del sistema`.
  - Botón `Reaplicar perfil` y botón de peligro `Desinstalar binario` (o `Eliminar emulador personalizado` si `plugin.is_custom`).

### 7.5 Vista 3 — `Biblioteca Steam` (`ui/view_steam.py`)
- **Cabecera:** Título `Biblioteca Steam` + badge contador (`X incluidos`) + botón compacto `🔑 API Key` (con check `✓` si ya está guardada; abre un diálogo limpio para pegar el token de SteamGridDB sin ocupar media pantalla permanentemente) + `Escanear` + `Descargar carátulas` + primario `🚀 Sincronizar con Steam`.
- **Barra de Filtro y Colecciones:**
  - Selector `Sistema` (`Todos los sistemas` o consola específica con contador).
  - Checkbox `Colección en Steam:` + `QComboBox` **editable** alimentado con:
    1. Sugerencia contextual automática (ej. el nombre del sistema filtrado, o `Por consola (automático)` cuando el filtro está en *Todos*).
    2. Todas las **colecciones existentes** detectadas en la cuenta de Steam del usuario (`📂 <Nombre> (<N> juegos)`).
    3. Escritura libre para crear una colección nueva con cualquier nombre personalizado.
  - Botón `Aplicar` para asignar esa colección a todos los juegos visibles en el filtro actual.
- **Cuadrícula de Pósters (`GamePosterCard`):**
  - Portada vertical `2:3` con esquinas redondeadas, checkbox de inclusión y título limpio con tooltip.
  - En la base de cada tarjeta, botón-píldora `📁 <Colección asignada> ▾`: al pulsarlo despliega un menú rápido con las colecciones existentes de Steam, la sugerencia de su consola, `✏️ Nueva colección personalizada…` y `Sin colección`.

### 7.6 Vista 4 — `Partidas y Backups` (`ui/view_saves.py`)
- **Cabecera:** Título `Partidas y Backups` + píldora en vivo `● Auto-sync activo (cada X min)` (o `○ Auto-sync inactivo`) + `+ Backup manual` + primario `⇄ Sincronizar ahora`.
- **Barra de Acciones y Política:**
  - Izquierda: Filtro de emulador (`Todos los emuladores` + integrados + personalizados) + `⬆ Subir al NAS` + `⬇ Bajar del NAS`.
  - Derecha:
    - `Sincronizar cada:` `QSpinBox` (`1` – `360`, sufijo ` min`).
    - `Guardar:` `QSpinBox` (`1` – `200`, sufijo ` backups`).
    - Botón `Aplicar` (persiste en `config.json`, poda backups sobrantes con `prune_backups_to_limit()` y, solo si cambió el intervalo en minutos y el timer está activo, solicita `sudo` para actualizar `nas-roms-saves-sync.timer` vía `update_saves_sync_timer()`).
- **Tabla de Backups:** Columnas limpias (`Fecha`, `Origen` con pill `NAS`/`Local`, `Tipo` con pill `AUTO`/`MANUAL`/`RESTORE`, `Tamaño`, `Acciones` con `Restaurar` y `Eliminar`), altura de fila `44px` cómoda para pantalla táctil de Steam Deck.

---

## 8. Fases de Ejecución (Hoja de Ruta de Código)

1. **Fase 1 — Núcleo v5.0, Modelos y Montaje Único RW:**
   - Actualizar `app/emunas/__init__.py` (`VERSION = "5.0.0"`), `models.py`, `config.py` (`migrate_config` v5, helpers de intervalo y backups, `mount_options` siempre `rw`), `i18n.py` y `services/mounts.py` (simplificación single-share + `saves_sync_timer_content(interval)` + `update_saves_sync_timer()`).
2. **Fase 2 — Motor Universal de Symlinks de Saves, Corrección de los 10 Plugins y Emuladores Personalizados:**
   - Actualizar `emulators/base.py`, `emulators/__init__.py` (`EXTENSION_SUGGESTIONS`, `get_all_emulators(cfg)`, `upsert/remove_custom_emulator`), los 10 plugins en `emulators/*.py`, `services/storage.py` (`link_unified_saves` con enlace en `heavy_storage`, soporte de `custom_saves_path`, override Flatpak automático e `is_saves_unified`) y `services/config_merger.py`.
3. **Fase 3 — Colecciones Inteligentes de Steam y Retención Dinámica de Backups:**
   - Actualizar `services/steam_vdf.py` (`list_steam_collections` y fusión no destructiva en `cloud-storage-namespace-1.json`), `services/artwork.py` (escaneo de emuladores personalizados y resolución de colección inicial) y `services/saves.py` (`get_max_saves_backups(cfg)` + `prune_backups_to_limit(cfg)`).
4. **Fase 4 — Nueva Interfaz Obsidian v5.0:**
   - Actualizar `ui/theme.py`, `ui/widgets.py`, `ui/main_window.py`, `ui/view_nas.py`, `ui/view_emulators.py`, `ui/view_steam.py` y `ui/view_saves.py`.
5. **Fase 5 — Batería de Pruebas v5.0 y Compilación AppImage:**
   - Actualizar tests legados de `read_only`/`dolphin_only`, añadir `tests/test_v5_0_suite.py`, ejecutar `PYTHONPATH=app python3 -m pytest -v tests/` y compilar `./build-appimage.sh`.

---

## 9. Plan de Verificación

### 9.1 Suite Automatizada (`pytest` + Build)
```bash
PYTHONPATH=app python3 -m pytest -v tests/
./build-appimage.sh
```
Casos obligatorios en `tests/test_v5_0_suite.py`:
- **Migración v5 y espacio único RW:** Verifica descarte de shares `dolphin_only`, colapso a un único share `Emulation` y ausencia de `ro` en opciones NFS/SMB.
- **Unificación real de saves en los 10 emuladores + emulador nuevo personalizado:** Verifica que tras `apply_emulator_profile()` (y tras registrar un emulador custom pegando su ruta por defecto con archivos previos), escribir partidas en `<nand_directory>/user/save` (Eden/Lichii), `<mlc_path>/usr/save` (Cemu), `dev_hdd0/home/00000001/savedata` (RPCS3), `MemoryCards` (PCSX2/DuckStation), `GC` y `Wii` separados (Dolphin), `saveDataPath` (shadPS4), `content_root` (Xenia) y la carpeta nativa del emulador custom escribe físicamente en `~/Emulation/saves/<id>/`, `is_saves_unified()` devuelve `True` y `sync_saves_for_share()` sincroniza esas partidas al NAS.
- **Colecciones existentes y nuevas en Steam:** Simula un `cloud-storage-namespace-1.json` con colecciones previas del usuario (con juegos de Steam reales dentro), añade juegos de EmuNAS tanto a una colección existente como a una nueva personalizada, y verifica que los juegos previos del usuario jamás se pierden.
- **Timer systemd e historial dinámico de backups:** Verifica `saves_sync_timer_content(15)` → `OnUnitActiveSec=15min` y poda exacta con `max_saves_backups=7` y `max_saves_backups=35`.
- **UI Headless Offscreen (`QT_QPA_PLATFORM=offscreen`):** Instancia `MainWindow`, las 4 vistas v5.0 y los nuevos diálogos (`AddCustomEmulatorDialog`, `EmulatorSettingsDialog`) sin errores en ES y EN.

### 9.2 Checklist Manual en Steam Deck
1. Abrir `EmuNAS-x86_64.AppImage` y comprobar la nueva vista *Espacio Emulation* (Hero Card + Bento 2×2 sin botones de carpeta extra ni solo lectura).
2. En *Emuladores*, pulsar `⚡ Aplicar perfiles`, confirmar el indicador `✓ Saves unificados` y probar `+ Añadir emulador` pegando la carpeta de guardado por defecto de un emulador adicional.
3. En *Biblioteca Steam*, desplegar la lista de colecciones, comprobar que aparecen las colecciones actuales de Steam, elegir una existente o crear una nueva personalizada y sincronizar.
4. En *Partidas y Backups*, cambiar los minutos de sincronización y el número de copias a guardar, pulsar `Aplicar` y verificar la actualización inmediata.
