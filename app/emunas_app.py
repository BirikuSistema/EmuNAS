#!/usr/bin/env python3
"""
EmuNAS — NAS ROMs Mounter for EmuDeck & SteamOS
================================================
Minimalist GUI + guided wizard to mount NAS shares (NFS or SMB) on SteamOS / Linux
and seamlessly link emulation ROM folders into EmuDeck / ES-DE.

License: MIT
"""
import argparse
import concurrent.futures
import copy
import datetime
import fcntl
import getpass
import ipaddress
import json
import locale
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    Signal = QtCore.Signal
except ImportError:  # pragma: no cover
    try:
        from PyQt6 import QtCore, QtGui, QtWidgets
        Signal = QtCore.pyqtSignal
    except ImportError:
        QtCore = QtGui = QtWidgets = Signal = None

if QtCore is not None:
    Qt = QtCore.Qt

APP_ID = "emunas"
APP_TITLE = "EmuNAS"
VERSION = "3.3.2"

GITHUB_REPO = "BirikuSistema/EmuNAS"
GITHUB_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RAW_PY_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/app/emunas_app.py"

HOME = Path.home()
USER = os.environ.get("USER") or getpass.getuser()
UID, GID = os.getuid(), os.getgid()
CONF_DIR = HOME / ".config" / "nas-roms"
CONF_FILE = CONF_DIR / "config.json"
LOG_FILE = CONF_DIR / "nas-roms.log"
SAVES_BACKUP_DIR = CONF_DIR / "saves_backups"
APPIMAGE_PATH_FILE = CONF_DIR / "appimage_path"
MOUNT_BASE = HOME / "mounts" / "NAS"
USER_PLACES_FILE = HOME / ".local" / "share" / "user-places.xbel"
SRM_USER_DATA_DIR = HOME / ".config" / "steam-rom-manager" / "userData"
SRM_CONFIG_FILE = SRM_USER_DATA_DIR / "userConfigurations.json"

SYS_DIR = "/etc/nas-roms"
ENSURE_SCRIPT = f"{SYS_DIR}/ensure-deps.sh"
PKG_FILE = f"{SYS_DIR}/packages"
CRED_FILE = f"{SYS_DIR}/smb-credentials"
ENSURE_UNIT = "nas-roms-ensure-deps.service"
SAVES_SYNC_SERVICE = "nas-roms-saves-sync.service"
SAVES_SYNC_TIMER = "nas-roms-saves-sync.timer"
UNIT_DIR = "/etc/systemd/system"

NON_CONSOLE_DIRS = {
    "bios",
    "saves",
    "saves_backups",
    "storage",
    "tools",
    "downloaded_media",
    "roms",
    "_emunas_backups",
    "srm_config",
}

SYSTEM_NAMES = {
    "3do": "3DO",
    "3ds": "Nintendo 3DS",
    "n3ds": "Nintendo 3DS",
    "amiga": "Commodore Amiga",
    "amstradcpc": "Amstrad CPC",
    "arcade": "Arcade",
    "atari2600": "Atari 2600",
    "atari5200": "Atari 5200",
    "atari7800": "Atari 7800",
    "atarist": "Atari ST",
    "atomiswave": "Sega Atomiswave",
    "c64": "Commodore 64",
    "cdimono1": "Philips CD-i",
    "colecovision": "ColecoVision",
    "cps1": "Capcom CPS-1",
    "cps2": "Capcom CPS-2",
    "cps3": "Capcom CPS-3",
    "dos": "MS-DOS",
    "dreamcast": "Sega Dreamcast",
    "fbneo": "FinalBurn Neo",
    "fds": "Famicom Disk System",
    "gameandwatch": "Game & Watch",
    "gamegear": "Sega Game Gear",
    "gb": "Game Boy",
    "gba": "Game Boy Advance",
    "gbc": "Game Boy Color",
    "gc": "Nintendo GameCube",
    "gamecube": "Nintendo GameCube",
    "genesis": "Sega Genesis",
    "intellivision": "Intellivision",
    "jaguar": "Atari Jaguar",
    "lynx": "Atari Lynx",
    "mame": "MAME",
    "mastersystem": "Master System",
    "megadrive": "Mega Drive",
    "model2": "Sega Model 2",
    "model3": "Sega Model 3",
    "msx": "MSX",
    "msx2": "MSX2",
    "n64": "Nintendo 64",
    "naomi": "Sega NAOMI",
    "naomi2": "Sega NAOMI 2",
    "nds": "Nintendo DS",
    "neogeo": "Neo Geo",
    "neogeocd": "Neo Geo CD",
    "nes": "Nintendo NES",
    "ngp": "Neo Geo Pocket",
    "ngpc": "Neo Geo Pocket Color",
    "pcengine": "PC Engine / TurboGrafx-16",
    "pcenginecd": "PC Engine CD",
    "pico8": "PICO-8",
    "ports": "PC Ports",
    "ps2": "PlayStation 2",
    "ps3": "PlayStation 3",
    "ps4": "PlayStation 4",
    "psp": "PlayStation Portable",
    "psvita": "PlayStation Vita",
    "psx": "PlayStation",
    "saturn": "Sega Saturn",
    "scummvm": "ScummVM",
    "sega32x": "Sega 32X",
    "segacd": "Sega CD",
    "sg-1000": "Sega SG-1000",
    "snes": "Super Nintendo",
    "supergrafx": "PC Engine SuperGrafx",
    "switch": "Nintendo Switch",
    "tg16": "TurboGrafx-16",
    "vectrex": "Vectrex",
    "virtualboy": "Virtual Boy",
    "wii": "Nintendo Wii",
    "wiiu": "Nintendo Wii U",
    "wonderswan": "WonderSwan",
    "wonderswancolor": "WonderSwan Color",
    "x68000": "Sharp X68000",
    "xbox": "Xbox",
    "xbox360": "Xbox 360",
    "zxspectrum": "ZX Spectrum",
}
KNOWN_SYSTEMS = set(SYSTEM_NAMES.keys())

NFS_VERSIONS = ["4.2", "4.1", "4", "3"]
SMB_VERSIONS = ["", "3.1.1", "3.0", "2.1"]
PROTO_LABEL = {"nfs": "NFS", "smb": "SMB"}


# =============================================================================
# Bilingual Localization (ES / EN)
# =============================================================================
def detect_default_lang() -> str:
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(var) or "").lower()
        if val:
            return "es" if val.startswith("es") else "en"
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("es"):
            return "es"
    except Exception:
        pass
    return "en"


TEXT = {
    "es": {
        "subtitle": "Tus carpetas de juegos del NAS sincronizadas con EmuDeck",
        "checking": "Comprobando…",
        "unconfigured": "Sin configurar",
        "nas_online": "● NAS conectado ({ip})",
        "nas_offline": "○ NAS no disponible ({ip})",
        "banner_deps": "Falta el soporte de red en SteamOS (habitual tras actualizar la consola). "
                       "Pulsa «Reparar conexión» abajo para restaurarlo.",
        "empty_title": "Aún no has sincronizado ninguna carpeta",
        "empty_sub": "Conecta la carpeta de ROMs de tu NAS mediante el asistente paso a paso.\n"
                     "Tus juegos estarán disponibles automáticamente cada vez que enciendas la consola.",
        "empty_btn": "Comenzar configuración guiada",
        "btn_add": "＋ Añadir carpeta",
        "btn_repair": "Reparar conexión",
        "btn_repair_tip": "Reinstala el soporte NFS/SMB tras actualizar SteamOS y vuelve a montar tus carpetas",
        "btn_uninstall": "Desinstalar",
        "st_synced": "● Sincronizada",
        "st_checking": "● Comprobando…",
        "st_disconnected": "○ Desconectada",
        "btn_open": "Abrir",
        "btn_config": "Configurar",
        "btn_remove": "Quitar",
        "consoles_line": "{count} consolas: {preview}",
        "more_suffix": " (+{n} más)",
        "folder_line": "Carpeta enlazada → {target}",
        "mount_line": "Montada en {mp}",
        "first_run_title": "<b>Preparar soporte para NAS en SteamOS</b>",
        "first_run_body": "Es necesario instalar el cliente de red (nfs-utils) para conectar con tu NAS.\n\n"
                          "¿Quieres instalarlo automáticamente ahora?",
        "first_run_yes": "Instalar ahora",
        "later": "Más tarde",
        "installing_deps": "Instalando soporte NAS en el sistema…",
        "wiz_edit": "Editar carpeta sincronizada",
        "wiz_new": "Configurar carpeta del NAS",
        "cancel": "Cancelar",
        "back": "← Atrás",
        "next": "Siguiente →",
        "step_1_kicker": "PASO 1 DE 3",
        "step_1_title": "Conectar con tu NAS",
        "step_1_sub": "Indica la dirección IP o nombre de tu NAS en la red local.",
        "step_2_kicker": "PASO 2 DE 3",
        "step_2_title": "Elegir carpeta del NAS",
        "step_2_sub": "Selecciona qué carpeta compartida de tu NAS contiene tus juegos.",
        "step_2_next": "Conectar y ver consolas →",
        "step_3_kicker": "PASO 3 DE 3",
        "step_3_title": "Consolas a sincronizar",
        "step_3_sub": "Marca las consolas que quieres enlazar en EmuDeck. Tus carpetas locales se respaldarán sin borrar nada.",
        "step_3_next": "Guardar y Sincronizar",
        "lbl_nas_ip": "Dirección IP o nombre de tu NAS:",
        "ph_nas_ip": "Ej. 192.168.1.50 o nas.local",
        "btn_scan": "Buscar en la red",
        "lbl_proto": "Modo de conexión:",
        "rad_nfs": "NFS (Recomendado — más rápido, sin contraseñas)",
        "rad_smb": "SMB / Samba (Con usuario y contraseña del NAS)",
        "nfs_hint": "En los <b>Permisos NFS</b> de tu NAS, autoriza la IP de esta consola: <b style='color:#60a5fa;'>{ip}</b>",
        "btn_copy_ip": "Copiar IP",
        "smb_user": "Usuario:",
        "smb_user_ph": "Usuario del NAS (vacío para invitado)",
        "smb_pass": "Contraseña:",
        "smb_pass_saved": "•••••• (guardada)",
        "smb_pass_ph": "Contraseña del NAS",
        "lbl_share": "Carpeta compartida en el NAS:",
        "btn_list_shares": "Buscar carpetas",
        "lbl_label": "Nombre para identificarla:",
        "lbl_emudeck": "Carpeta de ROMs de EmuDeck en esta consola:",
        "btn_change": "Cambiar…",
        "lbl_subdir": "Subcarpeta donde están las consolas:",
        "ph_filter": "Filtrar consolas (ej. switch, ps2, gc, snes…)",
        "btn_all": "Todas",
        "btn_none": "Ninguna",
        "err_bad_ip": "Introduce una IP o hostname válido para el NAS (ej. 192.168.1.50).",
        "err_no_share": "Selecciona o escribe la carpeta compartida del NAS.",
        "err_no_sys": "Marca al menos una consola de la lista.",
        "scan_busy": "Buscando servidores NAS en tu red local…",
        "scan_none": "No se detectó ningún NAS automáticamente. Escribe su IP manualmente.",
        "scan_pick": "Selecciona tu NAS:",
        "list_nfs_busy": "Buscando carpetas en el NAS…",
        "list_smb_busy": "Buscando carpetas SMB…",
        "probe_busy": "Conectando con el NAS…",
        "sync_busy": "Sincronizando carpetas con EmuDeck…",
        "update_busy": "Actualizando sincronización…",
        "repair_busy": "Reparando conexión y verificando carpetas…",
        "repair_ok": "Conexión reparada y todas las carpetas sincronizadas correctamente.",
        "repair_warn": "Se han reinstalado los paquetes del sistema, pero no se pudo conectar con: {bad}",
        "apply_warn": "Configuración guardada, pero hubo incidencias:\n\n{details}",
        "rm_confirm": "¿Dejar de sincronizar la carpeta «{name}» y restaurar sus carpetas locales en EmuDeck?",
        "uninst_title": "<b>Desinstalar EmuNAS</b>",
        "uninst_body": "• <b>Solo desconectar el NAS:</b> quita los montajes automáticos y devuelve las carpetas originales a EmuDeck.\n\n"
                       "• <b>Borrar todo por completo:</b> restaura EmuDeck y además elimina la aplicación, sus iconos y sus datos.",
        "uninst_mounts": "Solo desconectar el NAS",
        "uninst_purge": "Borrar todo por completo",
        "uninst_busy": "Desinstalando y restaurando carpetas…",
        "uninst_done": "EmuNAS se ha desinstalado por completo. La ventana se cerrará.",
        "wait_close": "Hay una operación en curso. Espera unos segundos a que termine.",
        "sudo_create": "Tu usuario («{user}») aún no tiene contraseña sudo.\n"
                       "¿Quieres crear una ahora? Se abrirá una terminal: escríbela dos veces.",
        "sudo_prompt": "Contraseña de administración (sudo) de «{user}»:",
        "sudo_wrong": "Contraseña incorrecta.",
        "lbl_mode": "Tipo de uso:",
        "mode_emudeck": "Sincronizar con EmuDeck (ROMs, partidas, BIOS…)",
        "mode_mount": "Solo conectar carpeta en Dolphin (sin tocar EmuDeck)",
        "chk_dolphin": "Añadir acceso directo en el panel lateral de Dolphin («Lugares»)",
        "chk_ro": "Protección Anti-Borrado (montar como Solo Lectura)",
        "chk_ro_tip": "Impide borrar o modificar juegos accidentalmente desde Dolphin o al desinstalar EmuDeck.",
        "step_2_next_mount": "Conectar y montar en Dolphin →",
        "lbl_extra_sync": "Sincronización adicional de EmuDeck (opcional):",
        "chk_sync_saves": "Partidas guardadas (Emulation/saves) — con backup previo automático antes de sincronizar",
        "chk_sync_bios": "Carpeta de BIOS compartida (Emulation/bios)",
        "chk_sync_media": "Carátulas y vídeos de ES-DE (downloaded_media)",
        "saves_ro_note": "Nota: Al activar la sincronización de partidas, el montaje se configura con escritura para poder guardar los cambios y backups en el NAS.",
        "badge_ro": "Solo lectura",
        "badge_dolphin": "Solo Dolphin",
        "btn_saves": "Partidas / Backups",
        "btn_srm_guide": "Guía Steam ROM Manager",
        "saves_title": "Partidas guardadas y Backups",
        "saves_sub": "EmuNAS mantiene tus partidas en local (para jugar sin conexión) y las sincroniza con el NAS cada 5 minutos, creando siempre un backup completo antes de modificar ningún archivo.",
        "saves_paths": "<b>Carpeta local:</b> {local}<br><b>Carpeta en NAS:</b> {nas}<br><b>Backups locales:</b> {backups}",
        "saves_sync_now": "⇄ Sincronizar (Auto)",
        "saves_btn_upload": "⬆ Subir equipo → NAS",
        "saves_btn_download": "⬇ Descargar NAS → equipo",
        "saves_backup_now": "Crear backup manual",
        "saves_open_backups": "Abrir carpeta de backups",
        "saves_restore": "Restaurar backup seleccionado",
        "saves_list_lbl": "Snapshots de backup disponibles (más recientes primero):",
        "saves_none": "Aún no hay backups creados.",
        "saves_sync_busy": "Creando backups (equipo + NAS) y sincronizando partidas…",
        "saves_backup_busy": "Creando snapshot de backup de tus partidas…",
        "saves_restore_busy": "Creando backup de seguridad y restaurando partidas…",
        "saves_sync_res": "Sincronización completada.\n• Copiadas al NAS: {up}\n• Copiadas al equipo: {down}\n• Backup equipo: {bak}\n• Backup NAS: {nas_bak}",
        "saves_sync_uptodate": "Tus partidas ya estaban sincronizadas al día (sin cambios).",
        "saves_backup_ok": "Backup creado correctamente:\n{path}",
        "saves_backup_empty": "No hay archivos de partidas en {path} todavía.",
        "saves_restore_confirm": "¿Restaurar el backup «{name}»?\n\nEmuNAS creará primero un backup automático de tus partidas actuales por seguridad antes de restaurar.",
        "saves_restore_ok": "Se han restaurado {count} archivos correctamente desde el backup.",
        "saves_pick_first": "Selecciona un backup de la lista primero.",
        "saves_init_title": "Primera sincronización de partidas",
        "saves_init_sub": "Elige qué hacer en esta primera sincronización para «{name}».\nPara evitar cualquier pérdida, EmuNAS creará automáticamente un backup completo de las partidas de este equipo y de las del NAS antes de copiar nada.",
        "saves_init_upload": "⬆ Subir las partidas de este equipo al NAS (priorizar este equipo)",
        "saves_init_download": "⬇ Descargar las partidas del NAS a este equipo (priorizar el NAS)",
        "saves_init_merge": "⇄ Combinar ambas automáticamente (conservar los archivos más recientes)",
        "saves_init_continue": "Continuar",
        "saves_confirm_upload": "¿Subir las partidas de este equipo hacia el NAS?\n\nSe creará automáticamente un backup completo tanto de tus partidas locales como de las del NAS antes de sobrescribir ningún archivo.",
        "saves_confirm_download": "¿Descargar las partidas del NAS hacia este equipo?\n\nSe creará automáticamente un backup completo tanto de tus partidas locales como de las del NAS antes de sobrescribir ningún archivo.",
        "srm_title": "Guía manual: Steam ROM Manager y EmuDeck",
        "srm_share_lbl": "Carpeta del NAS para guardar/cargar parsers de SRM:",
        "srm_export": "Exportar parsers SRM al NAS",
        "srm_import": "Importar parsers SRM del NAS",
        "srm_export_ok": "Configuración de parsers de Steam ROM Manager guardada en el NAS:\n{path}",
        "srm_import_confirm": "¿Importar los parsers de Steam ROM Manager desde el NAS?\n\nSe creará una copia de seguridad automática de tu configuración local actual antes de reemplazarla.",
        "srm_import_ok": "Parsers importados correctamente.\nAbre Steam ROM Manager (con Steam cerrado), revisa las rutas si cambian de usuario y pulsa Parse → Save to Steam.",
        "srm_not_found_local": "No se encontró el archivo local de parsers de Steam ROM Manager:\n{path}\n\nAbre Steam ROM Manager al menos una vez desde EmuDeck primero.",
        "srm_not_found_nas": "No hay ninguna configuración exportada en el NAS todavía ({path}).",
        "srm_no_share": "Configura y monta primero una carpeta de EmuDeck en el NAS.",
        "srm_guide_html": """
<h3 style="color:#f8fafc; margin-top:0;">Cómo mantener Steam ROM Manager sincronizado entre dispositivos</h3>
<p style="color:#cbd5e1;">EmuNAS comparte tus <b>ROMs, BIOS, carátulas y partidas</b> de forma automática, pero los accesos directos de Steam (<code>shortcuts.vdf</code>) deben generarse localmente en cada dispositivo (Steam Deck, Steam Machine, etc.) siguiendo estos pasos:</p>
<ol style="color:#e2e8f0; line-height:1.55;">
  <li><b>Usa la misma ruta de ROMs siempre que puedas:</b> En EmuDeck mantén la carpeta estándar (p. ej. <code>~/Emulation/roms</code>) y conecta este mismo NAS con EmuNAS en todos tus dispositivos.</li>
  <li><b>Cierra Steam por completo antes de usar Steam ROM Manager:</b> En Modo Escritorio, haz clic derecho en el icono de Steam (bandeja del sistema) → <b>Salir de Steam</b>. <i>Si Steam está abierto mientras guardas en SRM, Steam sobrescribirá tus cambios al cerrarse.</i></li>
  <li><b>Genera tu catálogo manualmente en cada dispositivo:</b>
    <ul>
      <li>Abre <b>EmuDeck → Steam ROM Manager</b>.</li>
      <li>Pulsa <b>Preview</b> → <b>Parse</b> (verás los juegos montados desde tu NAS).</li>
      <li>Pulsa <b>Save to Steam</b> y espera a que termine el guardado.</li>
    </ul>
  </li>
  <li><b>Reutilizar tus parsers personalizados (opcional):</b> Si has ajustado parsers o excepciones en un equipo, usa <b>«Exportar parsers SRM al NAS»</b> abajo y luego <b>«Importar parsers SRM del NAS»</b> en tu otro dispositivo (si cambia el nombre de usuario entre equipos, verifica la ruta de ROMs en Settings dentro de SRM).</li>
</ol>
""",
        "btn_update": "v{ver} · Buscar actualizaciones",
        "btn_update_avail": "⬆ Actualizar a v{ver}",
        "upd_checking": "Buscando actualizaciones en GitHub…",
        "upd_busy": "Descargando e instalando EmuNAS v{ver}…",
        "upd_uptodate": "Ya tienes la última versión de EmuNAS (v{ver}).",
        "upd_avail_title": "<b>Nueva versión disponible: EmuNAS v{ver}</b>",
        "upd_avail_body": "Versión instalada: v{cur}\nNueva versión: v{new}\n\n¿Descargar e instalar la actualización ahora?",
        "upd_install_btn": "Actualizar ahora",
        "upd_done": "EmuNAS se ha actualizado correctamente a la versión v{ver}.\n\n¿Quieres reiniciar la aplicación ahora para usar la nueva versión?",
        "upd_err": "No se pudo comprobar si hay actualizaciones:\n{err}",
    },
    "en": {
        "subtitle": "Your NAS game folders seamlessly synced with EmuDeck",
        "checking": "Checking…",
        "unconfigured": "Not configured",
        "nas_online": "● NAS connected ({ip})",
        "nas_offline": "○ NAS unreachable ({ip})",
        "banner_deps": "Network client support is missing in SteamOS (common after a system update). "
                       "Click «Repair connection» below to restore it.",
        "empty_title": "No folders synced yet",
        "empty_sub": "Connect your NAS ROMs folder using the step-by-step assistant.\n"
                     "Your games will be available automatically every time you power on your device.",
        "empty_btn": "Start guided setup",
        "btn_add": "＋ Add folder",
        "btn_repair": "Repair connection",
        "btn_repair_tip": "Reinstalls NFS/SMB support after a SteamOS update and remounts your shares",
        "btn_uninstall": "Uninstall",
        "st_synced": "● Synced",
        "st_checking": "● Checking…",
        "st_disconnected": "○ Disconnected",
        "btn_open": "Open",
        "btn_config": "Configure",
        "btn_remove": "Remove",
        "consoles_line": "{count} systems: {preview}",
        "more_suffix": " (+{n} more)",
        "folder_line": "Linked folder → {target}",
        "mount_line": "Mounted at {mp}",
        "first_run_title": "<b>Set up NAS support on SteamOS</b>",
        "first_run_body": "The system network client (nfs-utils) needs to be installed to connect to your NAS.\n\n"
                          "Would you like EmuNAS to install it automatically now?",
        "first_run_yes": "Install now",
        "later": "Later",
        "installing_deps": "Installing NAS support packages…",
        "wiz_edit": "Edit synced folder",
        "wiz_new": "Configure NAS folder",
        "cancel": "Cancel",
        "back": "← Back",
        "next": "Next →",
        "step_1_kicker": "STEP 1 OF 3",
        "step_1_title": "Connect to your NAS",
        "step_1_sub": "Enter your NAS IP address or local hostname.",
        "step_2_kicker": "STEP 2 OF 3",
        "step_2_title": "Choose NAS folder",
        "step_2_sub": "Select which shared folder on your NAS contains your games.",
        "step_2_next": "Connect & scan systems →",
        "step_3_kicker": "STEP 3 OF 3",
        "step_3_title": "Systems to sync",
        "step_3_sub": "Check the console folders to link in EmuDeck. Local folders are safely backed up and never deleted.",
        "step_3_next": "Save & Sync",
        "lbl_nas_ip": "NAS IP address or hostname:",
        "ph_nas_ip": "e.g. 192.168.1.50 or nas.local",
        "btn_scan": "Scan network",
        "lbl_proto": "Connection protocol:",
        "rad_nfs": "NFS (Recommended — faster on Linux/SteamOS, no password needed)",
        "rad_smb": "SMB / Samba (NAS username and password)",
        "nfs_hint": "In your NAS <b>NFS Permissions</b>, allow this device's IP: <b style='color:#60a5fa;'>{ip}</b>",
        "btn_copy_ip": "Copy IP",
        "smb_user": "Username:",
        "smb_user_ph": "NAS username (blank for guest)",
        "smb_pass": "Password:",
        "smb_pass_saved": "•••••• (saved)",
        "smb_pass_ph": "NAS password",
        "lbl_share": "Shared folder on NAS:",
        "btn_list_shares": "List folders",
        "lbl_label": "Display name:",
        "lbl_emudeck": "Local EmuDeck ROMs folder:",
        "btn_change": "Browse…",
        "lbl_subdir": "Subfolder containing systems:",
        "ph_filter": "Filter systems (e.g. switch, ps2, gc, snes…)",
        "btn_all": "All",
        "btn_none": "None",
        "err_bad_ip": "Please enter a valid IP address or hostname for your NAS (e.g. 192.168.1.50).",
        "err_no_share": "Please select or type the NAS shared folder path.",
        "err_no_sys": "Please check at least one system from the list.",
        "scan_busy": "Scanning local network for NAS devices…",
        "scan_none": "No NAS servers detected automatically. Please enter the IP manually.",
        "scan_pick": "Select your NAS:",
        "list_nfs_busy": "Querying NFS shares on NAS…",
        "list_smb_busy": "Querying SMB shares…",
        "probe_busy": "Connecting to NAS…",
        "sync_busy": "Syncing folders with EmuDeck…",
        "update_busy": "Updating sync configuration…",
        "repair_busy": "Repairing connection and verifying folders…",
        "repair_ok": "Connection repaired and all folders synced successfully.",
        "repair_warn": "System packages reinstalled, but could not connect to: {bad}",
        "apply_warn": "Configuration saved, with some issues:\n\n{details}",
        "rm_confirm": "Stop syncing «{name}» and restore original local folders in EmuDeck?",
        "uninst_title": "<b>Uninstall EmuNAS</b>",
        "uninst_body": "• <b>Disconnect NAS only:</b> removes automounts and restores original EmuDeck folders.\n\n"
                       "• <b>Remove everything completely:</b> restores EmuDeck and also deletes the app, icons, and settings.",
        "uninst_mounts": "Disconnect NAS only",
        "uninst_purge": "Remove everything completely",
        "uninst_busy": "Uninstalling and restoring folders…",
        "uninst_done": "EmuNAS has been completely uninstalled. The window will now close.",
        "wait_close": "An operation is still running. Please wait a moment for it to finish.",
        "sudo_create": "Your user («{user}») has no sudo password yet.\n"
                       "Create one now? A terminal will open: type your new password twice.",
        "sudo_prompt": "Administrator (sudo) password for «{user}»:",
        "sudo_wrong": "Incorrect password.",
        "lbl_mode": "Usage mode:",
        "mode_emudeck": "Sync with EmuDeck (ROMs, saves, BIOS…)",
        "mode_mount": "Mount folder for Dolphin only (do not touch EmuDeck)",
        "chk_dolphin": "Add shortcut to Dolphin's «Places» sidebar",
        "chk_ro": "Anti-Deletion Protection (mount as Read-Only)",
        "chk_ro_tip": "Prevents deleting or modifying games accidentally from Dolphin or when uninstalling EmuDeck.",
        "step_2_next_mount": "Connect & mount in Dolphin →",
        "lbl_extra_sync": "Additional EmuDeck sync (optional):",
        "chk_sync_saves": "Saved games (Emulation/saves) — automatic pre-sync backup before every sync",
        "chk_sync_bios": "Shared BIOS folder (Emulation/bios)",
        "chk_sync_media": "ES-DE artwork & videos (downloaded_media)",
        "saves_ro_note": "Note: Enabling saves sync configures this mount as read-write so backups and saves can be written to the NAS.",
        "badge_ro": "Read-only",
        "badge_dolphin": "Dolphin only",
        "btn_saves": "Saves / Backups",
        "btn_srm_guide": "Steam ROM Manager Guide",
        "saves_title": "Saved Games & Backups",
        "saves_sub": "EmuNAS keeps your saves locally (so you can play offline) and syncs them with your NAS every 5 minutes, always creating a full backup snapshot before changing any file.",
        "saves_paths": "<b>Local folder:</b> {local}<br><b>NAS folder:</b> {nas}<br><b>Local backups:</b> {backups}",
        "saves_sync_now": "⇄ Sync (Auto)",
        "saves_btn_upload": "⬆ Upload device → NAS",
        "saves_btn_download": "⬇ Download NAS → device",
        "saves_backup_now": "Create manual backup",
        "saves_open_backups": "Open backups folder",
        "saves_restore": "Restore selected backup",
        "saves_list_lbl": "Available backup snapshots (newest first):",
        "saves_none": "No backups created yet.",
        "saves_sync_busy": "Creating backups (device + NAS) and syncing saves…",
        "saves_backup_busy": "Creating saves backup snapshot…",
        "saves_restore_busy": "Creating safety backup and restoring saves…",
        "saves_sync_res": "Sync complete.\n• Copied to NAS: {up}\n• Copied to device: {down}\n• Device backup: {bak}\n• NAS backup: {nas_bak}",
        "saves_sync_uptodate": "Your saves are already up to date (no changes needed).",
        "saves_backup_ok": "Backup created successfully:\n{path}",
        "saves_backup_empty": "There are no save files in {path} yet.",
        "saves_restore_confirm": "Restore backup «{name}»?\n\nEmuNAS will first create an automatic safety backup of your current saves before restoring.",
        "saves_restore_ok": "Successfully restored {count} files from the backup.",
        "saves_pick_first": "Please select a backup from the list first.",
        "saves_init_title": "First-time saves sync",
        "saves_init_sub": "Choose how to run this first saves sync for «{name}».\nTo prevent any data loss, EmuNAS will automatically create a full backup of BOTH this device's saves and the NAS saves before copying anything.",
        "saves_init_upload": "⬆ Upload saves from this device to the NAS (prefer this device)",
        "saves_init_download": "⬇ Download saves from the NAS to this device (prefer the NAS)",
        "saves_init_merge": "⇄ Merge both automatically (keep newest files)",
        "saves_init_continue": "Continue",
        "saves_confirm_upload": "Upload saves from this device to the NAS?\n\nA full automatic backup of both your local saves and NAS saves will be created before any file is overwritten.",
        "saves_confirm_download": "Download saves from the NAS to this device?\n\nA full automatic backup of both your local saves and NAS saves will be created before any file is overwritten.",
        "srm_title": "Manual Guide: Steam ROM Manager & EmuDeck",
        "srm_share_lbl": "NAS share to export/import SRM parsers:",
        "srm_export": "Export SRM parsers to NAS",
        "srm_import": "Import SRM parsers from NAS",
        "srm_export_ok": "Steam ROM Manager parser config saved to NAS:\n{path}",
        "srm_import_confirm": "Import Steam ROM Manager parsers from the NAS?\n\nAn automatic backup of your current local configuration will be created before replacing it.",
        "srm_import_ok": "Parsers imported successfully.\nOpen Steam ROM Manager (with Steam closed), verify paths if usernames differ, and click Parse → Save to Steam.",
        "srm_not_found_local": "Local Steam ROM Manager parser config not found:\n{path}\n\nOpen Steam ROM Manager at least once from EmuDeck first.",
        "srm_not_found_nas": "No exported configuration found on the NAS yet ({path}).",
        "srm_no_share": "Configure and mount an EmuDeck NAS share first.",
        "srm_guide_html": """
<h3 style="color:#f8fafc; margin-top:0;">How to keep Steam ROM Manager in sync across devices</h3>
<p style="color:#cbd5e1;">EmuNAS shares your <b>ROMs, BIOS, artwork, and saves</b> automatically, while Steam shortcuts (<code>shortcuts.vdf</code>) must be generated locally on each device (Steam Deck, Steam Machine, etc.) following these steps:</p>
<ol style="color:#e2e8f0; line-height:1.55;">
  <li><b>Keep the same ROMs path when possible:</b> Keep EmuDeck's standard folder (e.g. <code>~/Emulation/roms</code>) and connect the same NAS with EmuNAS on each device.</li>
  <li><b>Completely close Steam before running Steam ROM Manager:</b> In Desktop Mode, right-click the Steam tray icon → <b>Exit Steam</b>. <i>If Steam stays open while saving in SRM, Steam will overwrite your shortcuts on exit.</i></li>
  <li><b>Generate your library manually on each device:</b>
    <ul>
      <li>Open <b>EmuDeck → Steam ROM Manager</b>.</li>
      <li>Click <b>Preview</b> → <b>Parse</b> (your NAS-mounted games will appear).</li>
      <li>Click <b>Save to Steam</b> and wait for saving to finish.</li>
    </ul>
  </li>
  <li><b>Reuse custom parser settings (optional):</b> If you tweaked parsers on one device, use <b>«Export SRM parsers to NAS»</b> below and then <b>«Import SRM parsers from NAS»</b> on your other device (if usernames differ across machines, verify ROMs path in SRM Settings).</li>
</ol>
""",
        "btn_update": "v{ver} · Check for updates",
        "btn_update_avail": "⬆ Update to v{ver}",
        "upd_checking": "Checking GitHub for updates…",
        "upd_busy": "Downloading and installing EmuNAS v{ver}…",
        "upd_uptodate": "You are running the latest version of EmuNAS (v{ver}).",
        "upd_avail_title": "<b>Update available: EmuNAS v{ver}</b>",
        "upd_avail_body": "Installed version: v{cur}\nNew version: v{new}\n\nDownload and install this update now?",
        "upd_install_btn": "Update now",
        "upd_done": "EmuNAS has been updated to v{ver}.\n\nRestart the application now to load the new version?",
        "upd_err": "Could not check for updates:\n{err}",
    },
}


# =============================================================================
# Minimalist Modern Stylesheet
# =============================================================================
MINIMAL_QSS = """
QMainWindow, QDialog {
    background-color: #0f141c;
    color: #e6edf3;
    font-family: "Inter", "Noto Sans", "Cantarell", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #e6edf3;
}
QFrame#Card, QFrame#ShareCard {
    background-color: #161d28;
    border: 1px solid #232e3f;
    border-radius: 12px;
}
QFrame#ShareCard:hover {
    border-color: #304159;
    background-color: #19212e;
}
QLabel#Title {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#SectionTitle {
    font-size: 16px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#Muted {
    color: #8b98a9;
    font-size: 12px;
}
QLineEdit, QComboBox, QPlainTextEdit, QTextBrowser {
    background-color: #0b0f16;
    border: 1px solid #263244;
    border-radius: 8px;
    padding: 8px 12px;
    color: #f0f6fc;
    selection-background-color: #2563eb;
}
QFrame#SubCard {
    background-color: #101722;
    border: 1px solid #1f2d40;
    border-radius: 8px;
}
QCheckBox, QRadioButton {
    spacing: 8px;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #3b82f6;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #161d28;
    border: 1px solid #2e3d52;
    selection-background-color: #2563eb;
    color: #f0f6fc;
    padding: 4px;
}
QPushButton {
    background-color: #1c2533;
    border: 1px solid #2b394d;
    border-radius: 8px;
    padding: 8px 16px;
    color: #e6edf3;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #243042;
    border-color: #3b4d66;
}
QPushButton:pressed {
    background-color: #151c27;
}
QPushButton:disabled {
    background-color: #131922;
    border-color: #1c2430;
    color: #4b5563;
}
QPushButton#PrimaryBtn {
    background-color: #2563eb;
    border: 1px solid #3b82f6;
    color: #ffffff;
    font-weight: 600;
    padding: 9px 20px;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#SubtleBtn {
    background-color: transparent;
    border: 1px solid #263244;
    color: #9ca3af;
    padding: 6px 12px;
    font-size: 12px;
}
QPushButton#SubtleBtn:hover {
    background-color: #1c2533;
    color: #f0f6fc;
}
QPushButton#DangerSubtleBtn {
    background-color: transparent;
    border: 1px solid #3f2229;
    color: #fca5a5;
    padding: 6px 12px;
    font-size: 12px;
}
QPushButton#DangerSubtleBtn:hover {
    background-color: #31181e;
    border-color: #ef4444;
    color: #fecaca;
}
QListWidget {
    background-color: #0b0f16;
    border: 1px solid #232e3f;
    border-radius: 8px;
    outline: none;
    padding: 4px;
}
QListWidget::item {
    padding: 7px 10px;
    border-radius: 6px;
}
QListWidget::item:selected {
    background-color: #1e3a5f;
    color: #ffffff;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #283548;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #3b82f6;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


# =============================================================================
# Icon Generator (Programmatic PNG + QIcon, zero QtSvg dependency)
# =============================================================================
def create_app_icon() -> "QtGui.QIcon":
    icon = QtGui.QIcon()
    for size in (16, 32, 48, 64, 128, 256):
        icon.addPixmap(render_app_pixmap(size))
    return icon


def render_app_pixmap(size: int) -> "QtGui.QPixmap":
    pix = QtGui.QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
    s = float(size)

    bg_grad = QtGui.QLinearGradient(0, 0, s, s)
    bg_grad.setColorAt(0.0, QtGui.QColor("#1e293b"))
    bg_grad.setColorAt(1.0, QtGui.QColor("#0f172a"))
    p.setPen(QtGui.QPen(QtGui.QColor("#334155"), max(1.0, s * 0.02)))
    p.setBrush(QtGui.QBrush(bg_grad))
    m = s * 0.06
    p.drawRoundedRect(QtCore.QRectF(m, m, s - 2 * m, s - 2 * m), s * 0.22, s * 0.22)

    bay_w, bay_h = s * 0.58, s * 0.19
    bay_x = (s - bay_w) / 2.0
    bay1_y, bay2_y = s * 0.25, s * 0.50

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor("#3b82f6"))
    p.drawRoundedRect(QtCore.QRectF(bay_x, bay1_y, bay_w, bay_h), s * 0.05, s * 0.05)

    p.setBrush(QtGui.QColor("#2563eb"))
    p.drawRoundedRect(QtCore.QRectF(bay_x, bay2_y, bay_w, bay_h), s * 0.05, s * 0.05)

    dot_r = s * 0.032
    p.setBrush(QtGui.QColor("#ffffff"))
    p.drawEllipse(QtCore.QPointF(bay_x + bay_w - s * 0.09, bay1_y + bay_h / 2.0), dot_r, dot_r)
    p.setBrush(QtGui.QColor("#34d399"))
    p.drawEllipse(QtCore.QPointF(bay_x + bay_w - s * 0.09, bay2_y + bay_h / 2.0), dot_r, dot_r)

    p.setBrush(QtGui.QColor("#60a5fa"))
    bar_w = s * 0.28
    p.drawRoundedRect(QtCore.QRectF((s - bar_w) / 2.0, s * 0.77, bar_w, s * 0.045), s * 0.02, s * 0.02)

    p.end()
    return pix


def install_system_icons_and_desktop():
    """Saves PNG icons into XDG hicolor dirs and registers .desktop entries for KDE/GNOME."""
    if QtGui is None:
        return
    try:
        target_dir = HOME / ".local" / "share" / "nas-roms"
        target_dir.mkdir(parents=True, exist_ok=True)
        main_png = target_dir / "emunas.png"
        render_app_pixmap(256).save(str(main_png), "PNG")

        for sz in (48, 64, 128, 256):
            ic_dir = HOME / ".local" / "share" / "icons" / "hicolor" / f"{sz}x{sz}" / "apps"
            ic_dir.mkdir(parents=True, exist_ok=True)
            render_app_pixmap(sz).save(str(ic_dir / "emunas.png"), "PNG")

        launcher = target_dir / "lanzador.sh"
        exec_cmd = str(launcher) if launcher.exists() else f"python3 {Path(__file__).resolve()}"
        entry = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=EmuNAS\n"
            "GenericName=NAS ROMs Mounter for EmuDeck\n"
            "Comment=Mount NAS shares (NFS/SMB) and link ROMs in EmuDeck\n"
            f"Exec={exec_cmd}\n"
            f"Icon={main_png}\n"
            "Terminal=false\n"
            "Categories=Game;Utility;\n"
            "StartupNotify=true\n"
            "StartupWMClass=emunas\n"
        )
        apps_dir = HOME / ".local" / "share" / "applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        for name in ("emunas.desktop", "nas-roms.desktop"):
            p = apps_dir / name
            p.write_text(entry, encoding="utf-8")
            p.chmod(0o755)
    except OSError:
        pass


# =============================================================================
# Core System Utilities
# =============================================================================
def write_log(msg: str) -> None:
    try:
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            for line in str(msg).rstrip().splitlines() or [""]:
                f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {line}\n")
    except OSError:
        pass


def sh(args, timeout=None, input=None, env=None):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=input, env=env)
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "Timeout expired")


def bin_exists(name: str) -> bool:
    if shutil.which(name):
        return True
    return any(os.path.isfile(p) for p in (f"/usr/bin/{name}", f"/usr/sbin/{name}", f"/sbin/{name}"))


def nfs_installed() -> bool:
    return bin_exists("mount.nfs")


def cifs_installed() -> bool:
    return bin_exists("mount.cifs")


def port_open(host: str, port: int, timeout: float = 0.7) -> bool:
    try:
        with socket.create_connection((host.strip(), port), timeout=timeout):
            return True
    except OSError:
        return False


def valid_ip(ip: str) -> bool:
    try:
        ipaddress.IPv4Address(ip.strip())
        return True
    except ValueError:
        return False


def valid_host(host: str) -> bool:
    h = (host or "").strip()
    if not h or len(h) > 253 or any(c in h for c in " \t\n/\\:;\"'`$!&|<>"):
        return False
    if valid_ip(h):
        return True
    return bool(re.match(r"^[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)*$", h))


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        out = sh(["ip", "-4", "-o", "addr", "show", "scope", "global"]).stdout
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
        return m.group(1) if m else ""


def unit_name(path, suffix: str) -> str:
    r = sh(["systemd-escape", "-p", f"--suffix={suffix}", str(path)])
    if r.returncode != 0 or not r.stdout.strip():
        escaped = str(path).strip("/").replace("-", "\\x2d").replace("/", "-")
        return f"{escaped}.{suffix}"
    return r.stdout.strip()


def _unescape_mount(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def mounted_fstype(path) -> str:
    p = str(path)
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            types = [parts[2] for parts in (l.split() for l in f) if len(parts) > 2 and _unescape_mount(parts[1]) == p]
    except OSError:
        return ""
    for t in reversed(types):
        if t != "autofs":
            return t
    return types[-1] if types else ""


def is_net_mounted(path) -> bool:
    return mounted_fstype(path) in ("nfs", "nfs4", "cifs", "smb3")


def unit_enabled(unit: str) -> bool:
    out = sh(["systemctl", "is-enabled", unit]).stdout.strip()
    return out in ("enabled", "Enabled") or Path(f"/etc/systemd/system/multi-user.target.wants/{unit}").exists()


def sanitize_id(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "share"


def ignored_dir(name: str) -> bool:
    return (
        name.startswith((".", "#", "@", "$"))
        or name.lower() in ("system volume information", "lost+found", "$recycle.bin", "recycle", "aquota.user", "aquota.group")
    )


def detect_roms_path() -> str:
    for f in (HOME / "emudeck" / "settings.sh", HOME / ".config" / "EmuDeck" / "settings.sh"):
        if f.is_file():
            r = sh(["bash", "-c", 'source "$1" >/dev/null 2>&1; printf "%s" "$romsPath"', "_", str(f)], timeout=10)
            p = r.stdout.strip()
            if p and Path(p).is_dir():
                return p
    cands = [HOME / "Emulation" / "roms"]
    cands += sorted(Path("/run/media").glob("*/Emulation/roms")) + sorted(Path("/run/media").glob("*/*/Emulation/roms"))
    for c in cands:
        if c.is_dir():
            return str(c)
    return str(HOME / "Emulation" / "roms")


def has_password():
    r = sh(["passwd", "-S"], timeout=5)
    parts = r.stdout.split()
    if r.returncode == 0 and len(parts) > 1:
        return parts[1] != "NP"
    return None


def open_in_file_manager(path: Path):
    if not path.exists():
        return
    if shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def friendly_error(err: str, proto: str, steam_ip: str, lang: str = "es") -> str:
    e = err.lower()
    lip = steam_ip or local_ip() or "192.168.x.x"
    subnet = ".".join(lip.split(".")[:3]) + ".0/24" if valid_ip(lip) else "192.168.1.0/24"
    es = lang == "es"

    if "access denied" in e or ("permission denied" in e and proto == "nfs"):
        msg = (
            f"El NAS ha rechazado el permiso NFS para este dispositivo ({lip}).\n\n"
            f"Cómo solucionarlo en tu NAS:\n"
            f"• En Permisos NFS de la carpeta compartida, añade la IP {lip} (o la red {subnet}).\n"
            f"• Activa Lectura/Escritura y en 'Squash' elige «Asignar todos los usuarios a admin»."
            if es else
            f"The NAS rejected the NFS connection from this device ({lip}).\n\n"
            f"How to fix it on your NAS:\n"
            f"• In the shared folder's NFS Permissions, allow IP {lip} (or subnet {subnet}).\n"
            f"• Set Read/Write privileges and Squash to 'Map all users to admin'."
        )
    elif "permission denied" in e or "error(13)" in e or "logon failure" in e:
        msg = (
            "Usuario o contraseña SMB incorrectos, o sin permisos sobre esa carpeta."
            if es else
            "Incorrect SMB username/password, or insufficient permissions on this folder."
        )
    elif "no such file" in e or "error(2)" in e or "bad network name" in e:
        msg = (
            "El NAS indica que esa carpeta no existe o no tiene activado el servicio NFS/SMB."
            if es else
            "The NAS reports that this share path does not exist or NFS/SMB is not enabled on it."
        )
    elif "no route" in e or "timed out" in e or "connection refused" in e or "unreachable" in e or "error(115)" in e:
        msg = (
            "No se puede contactar con el NAS. Comprueba que esté encendido y con el servicio NFS/SMB activo."
            if es else
            "Could not reach the NAS. Make sure it is powered on and NFS/SMB is enabled."
        )
    else:
        msg = "No se pudo conectar con la carpeta del NAS." if es else "Could not connect to the NAS folder."

    detail = err.strip()
    if detail:
        msg += f"\n\n{'Detalle del sistema' if es else 'System details'}:\n{detail}"
    return msg


# =============================================================================
# Configuration Management
# =============================================================================
DEFAULT_CFG = {
    "lang": detect_default_lang(),
    "nas_ip": "",
    "steam_ip": "",
    "smb_user": "",
    "smb_password_saved": False,
    "roms_path": "",
    "shares": [],
    "installed_units": [],
    "links": [],
}


def load_cfg() -> dict:
    cfg = copy.deepcopy(DEFAULT_CFG)
    try:
        data = json.loads(CONF_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update(data)
    except (OSError, ValueError):
        pass
    if cfg.get("lang") not in ("es", "en"):
        cfg["lang"] = detect_default_lang()
    return cfg


def save_cfg(cfg: dict) -> None:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONF_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONF_FILE)


def new_share(name="Emulation", proto="nfs") -> dict:
    return {
        "id": sanitize_id(name),
        "name": name,
        "protocol": proto,
        "remote": "",
        "subdir": "",
        "mode": "systems",
        "systems": [],
        "target": "",
        "vers": "",
        "read_only": False,
        "sync_saves": False,
        "sync_bios": False,
        "sync_media": False,
        "dolphin_place": True,
        "saves_initialized": False,
    }


def share_mountpoint(s: dict) -> Path:
    return MOUNT_BASE / s["id"]


def share_source_dir(s: dict) -> Path:
    sub = (s.get("subdir") or "").strip("/")
    return share_mountpoint(s) / sub if sub and sub != "." else share_mountpoint(s)


def share_emulation_nas_base(s: dict) -> Path:
    mp = share_mountpoint(s)
    src = share_source_dir(s)
    if src != mp and src.name.lower() == "roms":
        return src.parent
    return mp


def remote_spec(nas_ip: str, s: dict) -> str:
    nas = nas_ip.strip()
    r = s["remote"].strip().rstrip("/")
    if s["protocol"] == "nfs":
        path = r if r.startswith("/") else "/" + r
        return f"{nas}:{path}"
    return f"//{nas}/{r.lstrip('/')}"


def fstype(s: dict) -> str:
    return "nfs" if s["protocol"] == "nfs" else "cifs"


def mount_options(s: dict, vers=None, probe=False, guest_smb=False) -> str:
    v = s.get("vers", "") if vers is None else vers
    ro = bool(s.get("read_only")) and not bool(s.get("sync_saves")) and not probe
    rw_flag = "ro" if ro else "rw"
    if s["protocol"] == "nfs":
        o = f"_netdev,{rw_flag},exec,noatime,soft,timeo=150,retrans=3"
        if v:
            o += f",vers={v}"
        if v == "3":
            o += ",nolock"
        if probe:
            o += ",retry=0"
        return o
    if guest_smb:
        o = f"_netdev,{rw_flag},exec,guest,uid={UID},gid={GID},file_mode=0775,dir_mode=0775,iocharset=utf8"
    else:
        o = f"_netdev,{rw_flag},exec,credentials={CRED_FILE},uid={UID},gid={GID},file_mode=0775,dir_mode=0775,iocharset=utf8"
    if v:
        o += f",vers={v}"
    return o


def protocols_in(cfg: dict) -> set:
    return {s["protocol"] for s in cfg["shares"]}


def packages_for(protocols) -> list:
    pk = ["nfs-utils"]
    if "smb" in protocols:
        pk.append("cifs-utils")
    return pk


# =============================================================================
# Privilege Escalation (sudo)
# =============================================================================
class Root:
    def __init__(self):
        self.password = None
        self.nopasswd = False

    def ready(self) -> bool:
        return self.nopasswd or self.password is not None

    def check_nopasswd(self) -> bool:
        self.nopasswd = sh(["sudo", "-n", "true"], timeout=10).returncode == 0
        return self.nopasswd

    def validate(self, pw: str) -> bool:
        ok = sh(["sudo", "-k", "-S", "-p", "", "true"], input=pw + "\n", timeout=20).returncode == 0
        if ok:
            self.password = pw
        return ok

    def run(self, args, timeout=120):
        if self.nopasswd:
            r = sh(["sudo", "-n"] + list(args), timeout=timeout)
        else:
            r = sh(["sudo", "-k", "-S", "-p", ""] + list(args), input=(self.password or "") + "\n", timeout=timeout)
        write_log(f"# {' '.join(map(str, args))} -> {r.returncode}")
        if r.stdout.strip() or r.stderr.strip():
            write_log((r.stdout + r.stderr).strip())
        return r

    def run_ok(self, args, timeout=120):
        r = self.run(args, timeout)
        if r.returncode != 0:
            raise RuntimeError(f"Command failed «{' '.join(map(str, args))}»:\n{(r.stderr or r.stdout).strip()}")
        return r

    def write_file(self, dest: str, content: str, mode="0644"):
        fd, tmp = tempfile.mkstemp(prefix="emunas-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
            self.run_ok(["install", "-D", "-m", mode, "-o", "root", "-g", "root", tmp, dest])
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass


# =============================================================================
# Systemd & Cross-Distro Self-Healing Script
# =============================================================================
ENSURE_SCRIPT_CONTENT = r"""#!/bin/bash
PKGS=$(cat /etc/nas-roms/packages 2>/dev/null)
[ -z "$PKGS" ] && PKGS="nfs-utils"

has() { [ -x "/usr/bin/$1" ] || [ -x "/usr/sbin/$1" ] || [ -x "/sbin/$1" ] || command -v "$1" >/dev/null 2>&1; }
missing=""
for p in $PKGS; do
    case "$p" in
        nfs-utils)  has mount.nfs  || missing="$missing $p" ;;
        cifs-utils) has mount.cifs || missing="$missing $p" ;;
    esac
done
[ -z "$missing" ] && exit 0

if command -v pacman >/dev/null 2>&1; then
    RO_ENABLED=0
    if command -v steamos-readonly >/dev/null 2>&1; then
        steamos-readonly status 2>/dev/null | grep -qi '^enabled' && RO_ENABLED=1
        steamos-readonly disable || true
    fi
    restore_ro() { [ "$RO_ENABLED" = 1 ] && steamos-readonly enable || true; }
    trap restore_ro EXIT
    pacman-key --init
    pacman-key --populate archlinux holo 2>/dev/null || pacman-key --populate archlinux
    for i in $(seq 1 12); do
        if pacman -Sy --noconfirm --needed $missing; then exit 0; fi
        sleep 5
    done
    exit 1
elif command -v apt-get >/dev/null 2>&1; then
    apt_pkgs=""
    for p in $missing; do
        case "$p" in
            nfs-utils)  apt_pkgs="$apt_pkgs nfs-common" ;;
            cifs-utils) apt_pkgs="$apt_pkgs cifs-utils" ;;
        esac
    done
    DEBIAN_FRONTEND=noninteractive apt-get update -qq && apt-get install -y $apt_pkgs
elif command -v dnf >/dev/null 2>&1; then
    dnf install -y $missing
fi
"""

ENSURE_UNIT_CONTENT = f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Reinstall nfs-utils/cifs-utils after SteamOS updates
After=local-fs.target network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={ENSURE_SCRIPT}
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
"""


def _esc_unit(v: str) -> str:
    return v.replace("%", "%%")


def mount_unit_content(nas_ip: str, s: dict, guest_smb: bool = False) -> str:
    return f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS Share: {_esc_unit(s['name'])} ({_esc_unit(remote_spec(nas_ip, s))})
Wants=network-online.target {ENSURE_UNIT}
After=network-online.target {ENSURE_UNIT}

[Mount]
What={_esc_unit(remote_spec(nas_ip, s))}
Where={_esc_unit(str(share_mountpoint(s)))}
Type={fstype(s)}
Options={_esc_unit(mount_options(s, guest_smb=guest_smb))}
TimeoutSec=30
"""


def automount_unit_content(s: dict) -> str:
    return f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS Automount: {_esc_unit(s['name'])}

[Automount]
Where={_esc_unit(str(share_mountpoint(s)))}
TimeoutIdleSec=0

[Install]
WantedBy=multi-user.target
"""


def _sync_saves_exec_cmd() -> str:
    launcher = HOME / ".local" / "share" / "nas-roms" / "lanzador.sh"
    if launcher.exists():
        return f'"{launcher}" --sync-saves'
    return f'"{sys.executable}" "{Path(__file__).resolve()}" --sync-saves'


def saves_sync_service_content() -> str:
    return f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Periodic EmuDeck saves backup and NAS sync
After=network-online.target

[Service]
Type=oneshot
User={USER}
Environment=HOME={HOME}
ExecStart={_sync_saves_exec_cmd()}
"""


def saves_sync_timer_content() -> str:
    return f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Sync EmuDeck saves every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
Persistent=false

[Install]
WantedBy=timers.target
"""


# =============================================================================
# Dolphin Sidebar (Places) & Saves Backup/Sync Engine
# =============================================================================
def _register_xbel_namespaces():
    ET.register_namespace("bookmark", "http://www.freedesktop.org/standards/desktop-bookmarks")
    ET.register_namespace("kdepriv", "http://www.kde.org/kdepriv")
    ET.register_namespace("mime", "http://www.freedesktop.org/standards/shared-mime-info")


def _is_emunas_bookmark(bm: ET.Element) -> bool:
    for elem in bm.iter():
        tag_name = elem.tag.rsplit("}", 1)[-1]
        txt = (elem.text or "").strip()
        if tag_name == "ID" and txt.startswith("emunas-"):
            return True
        if tag_name == "emunas_place" and txt.lower() == "true":
            return True
    return False


def _load_or_create_xbel(places_file: Path):
    _register_xbel_namespaces()
    if places_file.is_file() and places_file.stat().st_size > 0:
        bak = places_file.with_name(places_file.name + ".emunas.bak")
        if not bak.exists():
            try:
                shutil.copy2(str(places_file), str(bak))
            except OSError:
                pass
        tree = ET.parse(places_file)
        return tree, tree.getroot()
    root_el = ET.Element("xbel")
    return ET.ElementTree(root_el), root_el


def _write_xbel(tree: ET.ElementTree, root_el: ET.Element, places_file: Path):
    places_file.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(ET, "indent"):
        ET.indent(tree, space=" ")
    xml_body = ET.tostring(root_el, encoding="unicode")
    content = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xbel>\n' + xml_body + "\n"
    tmp = places_file.with_suffix(".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(places_file)


def _make_emunas_bookmark(s: dict) -> ET.Element:
    mp = Path(os.path.abspath(str(share_mountpoint(s))))
    bm = ET.Element("bookmark", {"href": mp.as_uri()})
    title = ET.SubElement(bm, "title")
    title.text = f"NAS: {s['name']}"
    info = ET.SubElement(bm, "info")
    meta_fd = ET.SubElement(info, "metadata", {"owner": "http://freedesktop.org"})
    ET.SubElement(meta_fd, "{http://www.freedesktop.org/standards/desktop-bookmarks}icon", {"name": "folder-remote"})
    meta_kde = ET.SubElement(info, "metadata", {"owner": "http://www.kde.org"})
    el_id = ET.SubElement(meta_kde, "ID")
    el_id.text = f"emunas-{s['id']}"
    el_sys = ET.SubElement(meta_kde, "isSystemItem")
    el_sys.text = "false"
    el_em = ET.SubElement(meta_kde, "emunas_place")
    el_em.text = "true"
    return bm


def sync_dolphin_places(cfg: dict, places_file: Optional[Path] = None):
    pf = places_file or USER_PLACES_FILE
    wanted = [s for s in cfg.get("shares", []) if s.get("dolphin_place", True)]
    if not wanted and not pf.exists():
        return
    try:
        tree, root_el = _load_or_create_xbel(pf)
    except (ET.ParseError, OSError) as e:
        write_log(f"Dolphin places skipped: {e}")
        return
    for bm in list(root_el.findall("bookmark")):
        if _is_emunas_bookmark(bm):
            root_el.remove(bm)
    for s in wanted:
        root_el.append(_make_emunas_bookmark(s))
    try:
        _write_xbel(tree, root_el, pf)
    except OSError as e:
        write_log(f"Could not write Dolphin places: {e}")


def remove_all_dolphin_places(places_file: Optional[Path] = None):
    pf = places_file or USER_PLACES_FILE
    if not pf.is_file():
        return
    try:
        tree, root_el = _load_or_create_xbel(pf)
    except (ET.ParseError, OSError):
        return
    changed = False
    for bm in list(root_el.findall("bookmark")):
        if _is_emunas_bookmark(bm):
            root_el.remove(bm)
            changed = True
    if changed:
        try:
            _write_xbel(tree, root_el, pf)
        except OSError:
            pass


def detect_saves_path(cfg: dict) -> Path:
    roms = Path(cfg.get("roms_path") or detect_roms_path()).expanduser()
    return roms.parent / "saves"


def _saves_nas_dir(s: dict) -> Path:
    return share_emulation_nas_base(s) / "saves"


def _saves_nas_backups_dir(s: dict) -> Path:
    return share_emulation_nas_base(s) / "saves_backups"


def _hostname_tag() -> str:
    return sanitize_id(socket.gethostname() or "steamos")


def _ignored_save_name(name: str) -> bool:
    low = name.lower()
    return (
        name in (".DS_Store", "Thumbs.db", "desktop.ini")
        or name.startswith(".emunas")
        or low.endswith((".tmp", ".bak.tmp", ".part", ".lck"))
    )


def _walk_saves_files(root_dir: Path) -> dict:
    """Walks root_dir following directory symlinks (with inode cycle guard) and returns {rel_posix: Path}."""
    result = {}
    if not root_dir.exists():
        return result
    seen_dirs = set()
    try:
        st_root = os.stat(root_dir)
        seen_dirs.add((st_root.st_dev, st_root.st_ino))
    except OSError:
        return result

    def _walk(cur_dir: Path, rel_prefix: str):
        try:
            entries = sorted(os.scandir(cur_dir), key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            name = entry.name
            if _ignored_save_name(name):
                continue
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            full_path = cur_dir / name
            try:
                st = os.stat(full_path)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                key = (st.st_dev, st.st_ino)
                if key in seen_dirs:
                    continue
                seen_dirs.add(key)
                _walk(full_path, rel)
            elif stat.S_ISREG(st.st_mode):
                result[rel] = full_path

    _walk(root_dir, "")
    return result


def _atomic_copy_file(src: Path, dst: Path):
    if not dst.parent.is_dir():
        dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_tmp_", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        shutil.copyfile(str(src), str(tmp_path))
        try:
            shutil.copystat(str(src), str(tmp_path))
        except OSError:
            try:
                st = os.stat(src)
                os.utime(tmp_path, (st.st_atime, st.st_mtime))
            except OSError:
                pass
        os.replace(str(tmp_path), str(dst))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _prune_old_backups(backup_dir: Path, keep: int = 20):
    for pat in ("saves_*_local_*.tar.gz", "saves_*_NAS_*.tar.gz", "saves_*.tar.gz"):
        try:
            if pat == "saves_*.tar.gz":
                archives = [
                    p
                    for p in backup_dir.iterdir()
                    if p.is_file()
                    and p.name.startswith("saves_")
                    and p.name.endswith(".tar.gz")
                    and "_local_" not in p.name
                    and "_NAS_" not in p.name
                ]
            else:
                archives = [p for p in backup_dir.glob(pat) if p.is_file()]
            archives.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            for old in archives[keep:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass


def _write_tar_snapshot(files: dict, bdir: Path, prefix_name: str) -> Path:
    bdir.mkdir(parents=True, exist_ok=True)
    name = f"{prefix_name}.tar.gz"
    out_path = bdir / name
    if out_path.exists():
        idx = 2
        while (bdir / f"{prefix_name}_{idx}.tar.gz").exists():
            idx += 1
        name = f"{prefix_name}_{idx}.tar.gz"
        out_path = bdir / name

    fd, tmp = tempfile.mkstemp(prefix=".emunas_bak_", suffix=".tar.gz", dir=str(bdir))
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        with tarfile.open(tmp_path, "w:gz") as tf:
            for rel, src_file in sorted(files.items()):
                tf.add(str(src_file), arcname=rel, recursive=False)
        os.replace(str(tmp_path), str(out_path))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    _prune_old_backups(bdir, keep=20)
    return out_path


def create_saves_backup(
    local_saves: Path,
    nas_backups_root: Optional[Path] = None,
    reason: str = "pre-sync",
    local_backup_dir: Optional[Path] = None,
) -> Optional[Path]:
    files = _walk_saves_files(local_saves)
    if not files:
        return None
    bdir = local_backup_dir or SAVES_BACKUP_DIR
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    host = _hostname_tag()
    prefix = f"saves_{stamp}_{host}_local_{sanitize_id(reason)}"
    out_path = _write_tar_snapshot(files, bdir, prefix)

    if nas_backups_root is not None:
        try:
            nas_host_dir = nas_backups_root / host
            nas_host_dir.mkdir(parents=True, exist_ok=True)
            _atomic_copy_file(out_path, nas_host_dir / out_path.name)
            _prune_old_backups(nas_host_dir, keep=20)
        except OSError as e:
            write_log(f"NAS backup copy warning: {e}")

    return out_path


def create_nas_saves_backup(
    nas_saves: Path,
    nas_backups_root: Optional[Path] = None,
    local_backup_dir: Optional[Path] = None,
    share_id: str = "nas",
    reason: str = "pre-sync",
) -> Optional[Path]:
    files = _walk_saves_files(nas_saves)
    if not files:
        return None
    bdir = local_backup_dir or SAVES_BACKUP_DIR
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    prefix = f"saves_{stamp}_NAS_{sanitize_id(share_id)}_{sanitize_id(reason)}"
    out_path = _write_tar_snapshot(files, bdir, prefix)

    if nas_backups_root is not None:
        try:
            nas_snap_dir = nas_backups_root / "nas_snapshots"
            nas_snap_dir.mkdir(parents=True, exist_ok=True)
            _atomic_copy_file(out_path, nas_snap_dir / out_path.name)
            _prune_old_backups(nas_snap_dir, keep=20)
        except OSError as e:
            write_log(f"NAS snapshot copy warning: {e}")

    return out_path


def _files_differ(p1: Path, p2: Path) -> bool:
    try:
        with open(p1, "rb") as f1, open(p2, "rb") as f2:
            while True:
                b1 = f1.read(65536)
                b2 = f2.read(65536)
                if b1 != b2:
                    return True
                if not b1:
                    return False
    except OSError:
        return True


def sync_saves_for_share(
    log,
    cfg: dict,
    s: dict,
    force_backup: bool = False,
    direction: str = "auto",
    local_saves_override: Optional[Path] = None,
    local_backup_dir: Optional[Path] = None,
    require_mount_check: bool = True,
) -> dict:
    if direction not in ("auto", "upload", "download"):
        raise ValueError(f"Invalid saves sync direction: {direction}")
    if require_mount_check:
        mp = share_mountpoint(s)
        if not trigger_and_verify_mount(s, timeout_sec=15) or not is_net_mounted(mp):
            raise RuntimeError(f"NAS share «{s['name']}» is not mounted.")

    local_saves = local_saves_override or detect_saves_path(cfg)
    local_saves.mkdir(parents=True, exist_ok=True)
    nas_saves = _saves_nas_dir(s)
    nas_backups_root = _saves_nas_backups_dir(s)
    nas_saves.mkdir(parents=True, exist_ok=True)
    bdir = local_backup_dir or SAVES_BACKUP_DIR

    loc_files = _walk_saves_files(local_saves)
    nas_files = _walk_saves_files(nas_saves)

    to_nas, to_local = [], []
    for rel in sorted(set(loc_files) | set(nas_files)):
        in_loc = rel in loc_files
        in_nas = rel in nas_files
        if direction == "upload":
            if in_loc and not in_nas:
                to_nas.append((rel, loc_files[rel], nas_saves / rel, False))
            elif in_loc and in_nas:
                st_l = os.stat(loc_files[rel])
                st_n = os.stat(nas_files[rel])
                if (
                    st_l.st_size != st_n.st_size
                    or abs(st_l.st_mtime - st_n.st_mtime) > 2.0
                    or (st_l.st_size <= 32 * 1024 * 1024 and _files_differ(loc_files[rel], nas_files[rel]))
                ):
                    to_nas.append((rel, loc_files[rel], nas_saves / rel, True))
        elif direction == "download":
            if in_nas and not in_loc:
                to_local.append((rel, nas_files[rel], local_saves / rel, False))
            elif in_loc and in_nas:
                st_l = os.stat(loc_files[rel])
                st_n = os.stat(nas_files[rel])
                if (
                    st_l.st_size != st_n.st_size
                    or abs(st_l.st_mtime - st_n.st_mtime) > 2.0
                    or (st_l.st_size <= 32 * 1024 * 1024 and _files_differ(loc_files[rel], nas_files[rel]))
                ):
                    to_local.append((rel, nas_files[rel], local_saves / rel, True))
        else:
            if in_loc and not in_nas:
                to_nas.append((rel, loc_files[rel], nas_saves / rel, False))
            elif in_nas and not in_loc:
                to_local.append((rel, nas_files[rel], local_saves / rel, False))
            else:
                st_l = os.stat(loc_files[rel])
                st_n = os.stat(nas_files[rel])
                dt = st_l.st_mtime - st_n.st_mtime
                if abs(dt) <= 2.0 and st_l.st_size == st_n.st_size:
                    continue
                if dt > 2.0 or (abs(dt) <= 2.0 and st_l.st_mtime >= st_n.st_mtime):
                    to_nas.append((rel, loc_files[rel], nas_saves / rel, True))
                else:
                    to_local.append((rel, nas_files[rel], local_saves / rel, True))

    local_bak, nas_bak = None, None
    if to_nas or to_local or force_backup:
        log(f"Backup ({s['name']})...")
        reason = f"pre-{direction}"
        local_bak = create_saves_backup(local_saves, nas_backups_root, reason=reason, local_backup_dir=bdir)
        nas_bak = create_nas_saves_backup(
            nas_saves,
            nas_backups_root,
            local_backup_dir=bdir,
            share_id=s["id"],
            reason=reason,
        )

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    host = _hostname_tag()
    nas_over_dir = nas_backups_root / "overwritten" / f"{stamp}_{host}"
    loc_over_dir = bdir / "overwritten" / stamp

    if to_nas or to_local:
        log(f"Sync saves ({s['name']})...")

    for rel, src_f, dst_f, overwrite in to_nas:
        if overwrite and dst_f.exists():
            try:
                _atomic_copy_file(dst_f, nas_over_dir / rel)
                _atomic_copy_file(dst_f, loc_over_dir / rel)
            except OSError as e:
                write_log(f"Overwritten backup warning ({rel}): {e}")
        _atomic_copy_file(src_f, dst_f)

    for rel, src_f, dst_f, overwrite in to_local:
        if overwrite and dst_f.exists():
            try:
                _atomic_copy_file(dst_f, nas_over_dir / rel)
                _atomic_copy_file(dst_f, loc_over_dir / rel)
            except OSError as e:
                write_log(f"Overwritten backup warning ({rel}): {e}")
        _atomic_copy_file(src_f, dst_f)

    return {
        "uploaded": len(to_nas),
        "downloaded": len(to_local),
        "backup": str(local_bak or nas_bak or ""),
        "local_backup": str(local_bak) if local_bak else "",
        "nas_backup": str(nas_bak) if nas_bak else "",
        "direction": direction,
    }


def list_saves_backups(cfg: dict, local_backup_dir: Optional[Path] = None, require_mounted: bool = True) -> list:
    bdir = local_backup_dir or SAVES_BACKUP_DIR
    seen_names = set()
    items = []

    def _scan(d: Path, loc_label: str):
        if not d.is_dir():
            return
        try:
            for p in d.rglob("saves_*.tar.gz"):
                if not p.is_file() or p.name in seen_names:
                    continue
                seen_names.add(p.name)
                try:
                    st = p.stat()
                    items.append({
                        "name": p.name,
                        "path": str(p),
                        "location": loc_label,
                        "mtime": st.st_mtime,
                        "size": st.st_size,
                    })
                except OSError:
                    pass
        except OSError:
            pass

    _scan(bdir, "Local")
    for s in cfg.get("shares", []):
        if s.get("sync_saves") and (not require_mounted or is_net_mounted(share_mountpoint(s))):
            _scan(_saves_nas_backups_dir(s), f"NAS ({s['name']})")

    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


def restore_saves_backup(
    log,
    cfg: dict,
    archive_path: str,
    local_saves_override: Optional[Path] = None,
    local_backup_dir: Optional[Path] = None,
    push_to_nas: bool = True,
    require_mounted: bool = True,
) -> int:
    arc = Path(archive_path)
    if not arc.is_file():
        raise RuntimeError(f"Backup archive not found: {arc}")
    local_saves = local_saves_override or detect_saves_path(cfg)
    local_saves.mkdir(parents=True, exist_ok=True)

    nas_share = None
    for s in cfg.get("shares", []):
        if s.get("sync_saves") and (not require_mounted or is_net_mounted(share_mountpoint(s))):
            nas_share = s
            break
    nas_backups_root = _saves_nas_backups_dir(nas_share) if nas_share else None

    log("Pre-restore backup...")
    create_saves_backup(local_saves, nas_backups_root, reason="pre-restore", local_backup_dir=local_backup_dir)

    restored_paths = []
    now = time.time()
    with tarfile.open(arc, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel_parts = Path(member.name).parts
            if not rel_parts or Path(member.name).is_absolute() or ".." in rel_parts:
                continue
            dst = local_saves.joinpath(*rel_parts)
            if not dst.parent.is_dir():
                dst.parent.mkdir(parents=True, exist_ok=True)
            src_f = tf.extractfile(member)
            if src_f is None:
                continue
            fd, tmp = tempfile.mkstemp(prefix=".emunas_rst_", dir=str(dst.parent))
            tmp_path = Path(tmp)
            try:
                with os.fdopen(fd, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
                os.utime(tmp_path, (now, now))
                os.replace(str(tmp_path), str(dst))
                restored_paths.append((Path(*rel_parts).as_posix(), dst))
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

    if push_to_nas and nas_share is not None:
        nas_saves = _saves_nas_dir(nas_share)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        host = _hostname_tag()
        nas_over_dir = _saves_nas_backups_dir(nas_share) / "overwritten" / f"{stamp}_{host}_restore"
        for rel, loc_dst in restored_paths:
            nas_dst = nas_saves / rel
            try:
                if nas_dst.exists():
                    _atomic_copy_file(nas_dst, nas_over_dir / rel)
                _atomic_copy_file(loc_dst, nas_dst)
            except OSError as e:
                write_log(f"Restore NAS push warning ({rel}): {e}")

    return len(restored_paths)


def _srm_nas_dir(s: dict) -> Path:
    return share_emulation_nas_base(s) / "srm_config"


def export_srm_config(log, s: dict, srm_file: Optional[Path] = None) -> Path:
    src = srm_file or SRM_CONFIG_FILE
    if not src.is_file():
        raise FileNotFoundError(str(src))
    dst_dir = _srm_nas_dir(s)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / "userConfigurations.json"
    _atomic_copy_file(src, dst)
    return dst


def import_srm_config(log, s: dict, srm_file: Optional[Path] = None) -> Path:
    dst = srm_file or SRM_CONFIG_FILE
    src = _srm_nas_dir(s) / "userConfigurations.json"
    if not src.is_file():
        raise FileNotFoundError(str(src))
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file():
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = dst.with_name(f"userConfigurations.json.bak.{stamp}")
        shutil.copy2(str(dst), str(bak))
    _atomic_copy_file(src, dst)
    return dst


# =============================================================================
# Background Worker Operations
# =============================================================================
def scan_network(log, steam_ip: str):
    base_ip = steam_ip if valid_ip(steam_ip or "") else local_ip()
    if not base_ip:
        raise RuntimeError("Could not detect local network IP.")
    net = ipaddress.IPv4Network(f"{base_ip}/24", strict=False)
    log(f"{net}")

    def probe(ip):
        ip_str = str(ip)
        if ip_str == base_ip:
            return None
        nfs = port_open(ip_str, 2049, 0.45)
        smb = port_open(ip_str, 445, 0.45)
        return (ip_str, nfs, smb) if (nfs or smb) else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        found = [r for r in ex.map(probe, net.hosts()) if r]

    def resolve_name(ip_str):
        try:
            return socket.gethostbyaddr(ip_str)[0]
        except OSError:
            return ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        names = list(ex.map(resolve_name, [f[0] for f in found]))
    return [{"ip": f[0], "nfs": f[1], "smb": f[2], "host": n} for f, n in zip(found, names)]


def ensure_deps(log, root: Root, protocols, force=False):
    pk = packages_for(protocols)
    root.run_ok(["mkdir", "-p", SYS_DIR])
    root.write_file(ENSURE_SCRIPT, ENSURE_SCRIPT_CONTENT, "0755")
    root.write_file(PKG_FILE, " ".join(pk) + "\n")
    root.write_file(f"{UNIT_DIR}/{ENSURE_UNIT}", ENSURE_UNIT_CONTENT)
    root.run(["systemctl", "daemon-reload"])
    root.run(["systemctl", "enable", ENSURE_UNIT])
    missing = (not nfs_installed()) or ("smb" in protocols and not cifs_installed())
    if missing or force:
        log(", ".join(pk))
        r = root.run([ENSURE_SCRIPT], timeout=900)
        if r.returncode != 0:
            raise RuntimeError(
                "Could not install required packages. Please check your Internet connection.\n\n"
                + (r.stdout + r.stderr)[-600:]
            )
    if not nfs_installed() or ("smb" in protocols and not cifs_installed()):
        raise RuntimeError("NFS/SMB client utilities are still missing after installation.")


def write_credentials(root: Root, user: str, password: str):
    if "\n" in user or "\n" in password:
        raise RuntimeError("Username and password cannot contain newline characters.")
    root.write_file(CRED_FILE, f"username={user}\npassword={password}\n", "0600")


def _parse_showmount_line(line: str) -> str:
    line = line.strip()
    if not line:
        return ""
    m = re.match(r"^(/.*?)\s+(?:\S+|\*)\s*$", line)
    return m.group(1).strip() if m else line.split()[0]


def list_nfs_exports(log, root: Root, nas_ip: str):
    nas = nas_ip.strip()
    ensure_deps(log, root, {"nfs"})
    showmount = shutil.which("showmount") or ("/usr/sbin/showmount" if os.path.exists("/usr/sbin/showmount") else "showmount")
    log(nas)
    r = sh([showmount, "-e", "--no-headers", nas], timeout=15)
    exports = [_parse_showmount_line(l) for l in r.stdout.splitlines() if _parse_showmount_line(l)]
    if exports:
        return exports

    mp = MOUNT_BASE / ".explorar_root"
    mp.mkdir(parents=True, exist_ok=True)
    if is_net_mounted(mp):
        root.run(["umount", "-l", str(mp)])
    for v in ("4.2", "4.1", "4"):
        rm = root.run(["mount", "-t", "nfs", "-o", f"ro,soft,timeo=80,retrans=2,vers={v},retry=0", f"{nas}:/", str(mp)], timeout=20)
        if rm.returncode == 0:
            try:
                found = []
                for e in sorted(os.scandir(mp), key=lambda x: x.name.lower()):
                    if e.is_dir(follow_symlinks=False) and not ignored_dir(e.name):
                        found.append("/" + e.name)
                        if re.match(r"^(volume\d+|export|share|mnt)$", e.name, re.I):
                            try:
                                for sub in sorted(os.scandir(e.path), key=lambda x: x.name.lower()):
                                    if sub.is_dir(follow_symlinks=False) and not ignored_dir(sub.name):
                                        found.append(f"/{e.name}/{sub.name}")
                            except OSError:
                                pass
                if found:
                    return found
            finally:
                root.run(["umount", "-l", str(mp)])
                try:
                    mp.rmdir()
                except OSError:
                    pass

    raise RuntimeError(
        "The NAS did not return an automatic share list.\n"
        "Please enter the path manually (e.g. /volume1/Emulation on Synology/UGREEN or /Emulation on QNAP)."
    )


def list_smb_shares(log, nas_ip: str, user: str, password: str, lang: str = "es"):
    nas = nas_ip.strip()
    if not shutil.which("smbclient"):
        raise RuntimeError(
            "Escribe directamente el nombre de la carpeta compartida (ej. Emulation)."
            if lang == "es" else
            "Type the shared folder name directly (e.g. Emulation)."
        )
    env = dict(os.environ, PASSWD=password or "")
    cmd = ["smbclient", "-g", "-L", f"//{nas}"] + (["-U", user] if user else ["-N"])
    r = sh(cmd, timeout=20, env=env)
    shares = [l.split("|")[1] for l in r.stdout.splitlines() if l.startswith("Disk|")]
    if not shares:
        raise RuntimeError(friendly_error(r.stdout + r.stderr, "smb", "", lang))
    return [s for s in shares if not s.endswith("$")]


def scan_tree(base: Path, max_entries: int = 300) -> dict:
    """Scans up to 2 directory levels, skipping children of folders that already contain console names."""
    tree = {}

    def subdirs(p: Path):
        try:
            return sorted(
                (e.name for e in os.scandir(p) if e.is_dir(follow_symlinks=False) and not ignored_dir(e.name)),
                key=str.lower,
            )
        except OSError:
            return []

    tree["."] = subdirs(base)
    if sum(n.lower() in KNOWN_SYSTEMS for n in tree["."]) >= 2:
        return tree

    count = 0
    for d1 in tree["."]:
        tree[d1] = subdirs(base / d1)
        if sum(n.lower() in KNOWN_SYSTEMS for n in tree[d1]) >= 2 or len(tree[d1]) > 40:
            continue
        for d2 in tree[d1]:
            count += 1
            if count > max_entries:
                return tree
            tree[f"{d1}/{d2}"] = subdirs(base / d1 / d2)
    return tree


def _nfs_path_candidates(raw_remote: str) -> list:
    r = raw_remote.strip().rstrip("/")
    if not r.startswith("/"):
        r = "/" + r
    cands = [r]
    m = re.match(r"^/(?:volume\d+|export|share|mnt/[^/]+)/(.+)$", r)
    if m:
        short = "/" + m.group(1).lstrip("/")
        if short not in cands:
            cands.append(short)
    else:
        bare = r.lstrip("/")
        for prefix in ("/volume1", "/export", "/share"):
            alt = f"{prefix}/{bare}"
            if alt not in cands:
                cands.append(alt)
    return cands


def probe_share(log, root: Root, cfg: dict, share: dict, smb_password: str):
    lang = cfg.get("lang", "es")
    nas = cfg["nas_ip"].strip()
    ensure_deps(log, root, protocols_in(cfg) | {share["protocol"]})
    port = 2049 if share["protocol"] == "nfs" else 445
    if not port_open(nas, port, 2.0):
        raise RuntimeError(friendly_error("connection refused", share["protocol"], cfg.get("steam_ip", ""), lang))

    guest_smb = False
    wrote_creds = False
    if share["protocol"] == "smb":
        if not cfg.get("smb_user"):
            guest_smb = True
        elif smb_password:
            write_credentials(root, cfg["smb_user"], smb_password)
            wrote_creds = True
        elif root.run(["test", "-f", CRED_FILE]).returncode != 0:
            raise RuntimeError("Missing SMB password." if lang != "es" else "Introduce la contraseña SMB de tu NAS.")

    mp = MOUNT_BASE / ".explorar"
    mp.mkdir(parents=True, exist_ok=True)
    if is_net_mounted(mp):
        root.run(["umount", "-l", str(mp)])

    raw_remote = share["remote"].strip().rstrip("/")
    path_candidates = _nfs_path_candidates(raw_remote) if share["protocol"] == "nfs" else [raw_remote]
    versions = NFS_VERSIONS if share["protocol"] == "nfs" else SMB_VERSIONS
    used_vers, used_path, last_err = None, None, ""

    for cand_path in path_candidates:
        test_share = copy.deepcopy(share)
        test_share["remote"] = cand_path
        spec = remote_spec(nas, test_share)

        for v in versions:
            ver_desc = f"v{v}" if v else "auto"
            log(f"{spec} ({PROTO_LABEL[share['protocol']]} {ver_desc})")
            opts = mount_options(test_share, v, probe=True, guest_smb=guest_smb)
            r = root.run(["mount", "-t", fstype(share), "-o", opts, spec, str(mp)], timeout=40)
            if r.returncode == 0:
                used_vers = v
                used_path = cand_path
                break
            last_err = (r.stderr or r.stdout).strip()
        if used_vers is not None:
            break

    if used_vers is None:
        raise RuntimeError(friendly_error(last_err, share["protocol"], cfg.get("steam_ip", ""), lang))

    try:
        if not os.access(mp, os.R_OK | os.X_OK):
            raise RuntimeError(friendly_error("permission denied", share["protocol"], cfg.get("steam_ip", ""), lang))
        tree = scan_tree(mp)
    finally:
        root.run(["umount", "-l", str(mp)])
        try:
            mp.rmdir()
        except OSError:
            pass

    return {"vers": used_vers, "remote": used_path, "tree": tree, "wrote_creds": wrote_creds}


def plan_links(cfg: dict) -> dict:
    roms = Path(cfg["roms_path"] or detect_roms_path()).expanduser()
    backup_root = roms.parent / "roms_backup_nas"
    plan, owner = {}, {}
    for s in cfg["shares"]:
        src = share_source_dir(s)
        mode = s.get("mode", "systems")
        items = []
        if mode == "systems":
            items = [(roms / sys_, src / sys_, backup_root / sys_, "system", sys_, False) for sys_ in s.get("systems", [])]
            emu_base = share_emulation_nas_base(s)
            if s.get("sync_bios"):
                items.append((roms.parent / "bios", emu_base / "bios", backup_root / "_bios", "folder", f"{s['name']} (BIOS)", True))
            if s.get("sync_media"):
                items.append((roms.parent / "tools" / "downloaded_media", emu_base / "downloaded_media", backup_root / "_downloaded_media", "folder", f"{s['name']} (Media)", True))
        elif mode == "folder" and s.get("target"):
            t = Path(s["target"]).expanduser()
            items = [(t, src, t.parent / (t.name + ".backup-nas"), "folder", s["name"], False)]
        for link, target, backup, kind, label, seed in items:
            if str(link) in plan:
                raise RuntimeError(f"«{link.name}» is duplicated in «{owner[str(link)]}» and «{s['name']}».")
            plan[str(link)] = {
                "link": str(link),
                "target": str(target),
                "backup": str(backup),
                "kind": kind,
                "label": label,
                "seed_to_nas": seed,
            }
            owner[str(link)] = s["name"]
    return plan


def undo_link(rec: dict, log):
    link = Path(rec["link"])
    if link.is_symlink() and os.readlink(link) == rec["target"]:
        link.unlink()
        b = Path(rec["backup"])
        if b.exists() or b.is_symlink():
            shutil.move(str(b), str(link))
        elif rec.get("kind") == "system":
            link.mkdir(parents=True, exist_ok=True)


def _preserve_emudeck_metadata(local_dir: Path, nas_dir: Path):
    if not local_dir.is_dir() or local_dir.is_symlink():
        return
    for meta in ("systeminfo.txt", "metadata.txt"):
        src_meta = local_dir / meta
        dst_meta = nas_dir / meta
        if src_meta.is_file() and not dst_meta.exists():
            try:
                if nas_dir.is_dir():
                    shutil.copy2(str(src_meta), str(dst_meta))
            except OSError:
                pass


def _seed_local_dir_to_nas(local_dir: Path, nas_dir: Path, log):
    try:
        nas_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        write_log(f"Seed skipped (cannot create {nas_dir}): {e}")
        return
    if not local_dir.is_dir() or local_dir.is_symlink():
        return
    files = _walk_saves_files(local_dir)
    copied = 0
    for rel, src_file in files.items():
        dst_file = nas_dir / rel
        if not dst_file.exists():
            try:
                _atomic_copy_file(src_file, dst_file)
                copied += 1
            except OSError as e:
                write_log(f"Seed warning for {rel}: {e}")
    if copied:
        log(f"{nas_dir.name} (+{copied})")


def apply_links(log, cfg: dict):
    desired = plan_links(cfg)
    old = {r["link"]: r for r in cfg.get("links", [])}
    for path, rec in old.items():
        if path not in desired or desired[path]["target"] != rec["target"]:
            undo_link(rec, log)
    records, errors = [], []
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for path, rec in desired.items():
        link = Path(path)
        target = Path(rec["target"])
        try:
            if link.is_symlink() and os.readlink(link) == rec["target"]:
                records.append(old.get(path, rec))
                continue
            if link.exists() or link.is_symlink():
                if rec.get("seed_to_nas"):
                    _seed_local_dir_to_nas(link, target, log)
                else:
                    _preserve_emudeck_metadata(link, target)
                b = Path(rec["backup"])
                if b.exists() or b.is_symlink():
                    b = b.with_name(f"{b.name}.{stamp}")
                    rec["backup"] = str(b)
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(link), str(b))
            elif rec.get("seed_to_nas") and not target.exists():
                try:
                    target.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            link.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(rec["target"], link)
            records.append(rec)
        except OSError as e:
            errors.append(f"{link.name}: {e}")
    cfg["links"] = records
    return errors


def check_symlinks(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    test = path / ".emunas_test"
    try:
        if test.is_symlink():
            test.unlink()
        os.symlink("/tmp", test)
        test.unlink()
    except OSError:
        raise RuntimeError(
            f"The filesystem at {path} does not support symbolic links (exFAT SD card?). "
            "Format the SD card to ext4 in SteamOS or use internal storage."
        )


def stop_units(root: Root, units: list):
    autos = [u for u in units if u.endswith(".automount")]
    mounts = [u for u in units if u.endswith(".mount")]
    if autos:
        root.run(["systemctl", "disable", "--now"] + autos)
    if mounts:
        root.run(["systemctl", "stop"] + mounts)


def trigger_and_verify_mount(s: dict, timeout_sec: int = 20) -> bool:
    """Triggers systemd.automount via directory listing (not `ls -d`) and verifies mount + subdir."""
    mp = share_mountpoint(s)
    src = share_source_dir(s)
    if not is_net_mounted(mp):
        sh(["ls", str(src)], timeout=timeout_sec)
        for _ in range(10):
            if is_net_mounted(mp):
                break
            time.sleep(0.25)
            sh(["ls", str(mp)], timeout=5)
    return is_net_mounted(mp) and src.is_dir()


def apply_config(
    log,
    root: Root,
    cfg: dict,
    smb_password: str = None,
    force_deps: bool = False,
    initial_saves_directions: Optional[dict] = None,
):
    if not cfg.get("roms_path"):
        cfg["roms_path"] = detect_roms_path()
    shares = cfg["shares"]
    if shares and not valid_host(cfg["nas_ip"]):
        raise RuntimeError("Invalid NAS IP or hostname.")
    if any(s.get("mode", "systems") == "systems" for s in shares):
        check_symlinks(Path(cfg["roms_path"]).expanduser())
    plan_links(cfg)

    protos = protocols_in(cfg)
    ensure_deps(log, root, protos, force=force_deps)

    guest_smb = not bool(cfg.get("smb_user", "").strip())
    if "smb" in protos and not guest_smb:
        if smb_password:
            write_credentials(root, cfg["smb_user"], smb_password)
            cfg["smb_password_saved"] = True
        elif root.run(["test", "-f", CRED_FILE]).returncode != 0:
            raise RuntimeError("Missing SMB password.")

    log("systemd")
    root.run(["systemctl", "disable", "--now", "nas-roms-ensure-nfs.service"])
    root.run(["rm", "-f", f"{UNIT_DIR}/nas-roms-ensure-nfs.service", f"{SYS_DIR}/ensure-nfs.sh"])

    old_units = list(cfg.get("installed_units", []))
    stop_units(root, old_units)
    for s in shares:
        mp = share_mountpoint(s)
        if is_net_mounted(mp):
            root.run(["umount", "-l", str(mp)])

    new_units = []
    for s in shares:
        mp = share_mountpoint(s)
        mp.mkdir(parents=True, exist_ok=True)
        mu, au = unit_name(mp, "mount"), unit_name(mp, "automount")
        root.write_file(f"{UNIT_DIR}/{mu}", mount_unit_content(cfg["nas_ip"], s, guest_smb=guest_smb))
        root.write_file(f"{UNIT_DIR}/{au}", automount_unit_content(s))
        new_units += [mu, au]
    for u in set(old_units) - set(new_units):
        root.run(["rm", "-f", f"{UNIT_DIR}/{u}"])

    has_saves_sync = any(s.get("sync_saves") for s in shares)
    if has_saves_sync:
        root.write_file(f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}", saves_sync_service_content())
        root.write_file(f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", saves_sync_timer_content())
    else:
        root.run(["systemctl", "disable", "--now", SAVES_SYNC_TIMER, SAVES_SYNC_SERVICE])
        root.run(["rm", "-f", f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}"])

    root.run_ok(["systemctl", "daemon-reload"])
    for u in new_units:
        if u.endswith(".automount"):
            root.run_ok(["systemctl", "enable", "--now", u])
    if has_saves_sync:
        root.run_ok(["systemctl", "enable", "--now", SAVES_SYNC_TIMER])
    cfg["installed_units"] = new_units

    results = []
    for s in shares:
        log(s["name"])
        ok = trigger_and_verify_mount(s, timeout_sec=25)
        results.append((s["name"], ok))

    errors = apply_links(log, cfg)
    mounted_map = dict(results)
    for s in shares:
        if s.get("sync_saves") and mounted_map.get(s["name"]):
            direction = (initial_saves_directions or {}).get(s["id"]) or s.get("initial_saves_direction") or "auto"
            try:
                sync_saves_for_share(
                    log,
                    cfg,
                    s,
                    force_backup=not bool(s.get("saves_initialized")),
                    direction=direction,
                )
                s["saves_initialized"] = True
                s.pop("initial_saves_direction", None)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{s['name']} (saves): {e}")

    sync_dolphin_places(cfg)
    save_cfg(cfg)
    return {"results": results, "errors": errors}


def repair(log, root: Root, cfg: dict):
    return apply_config(log, root, cfg, None, force_deps=True)


def uninstall(log, root: Root, cfg: dict, purge_app: bool = False):
    for rec in cfg.get("links", []):
        undo_link(rec, log)
    cfg["links"] = []
    remove_all_dolphin_places()
    stop_units(root, cfg.get("installed_units", []))
    for s in cfg["shares"]:
        if is_net_mounted(share_mountpoint(s)):
            root.run(["umount", "-l", str(share_mountpoint(s))])
    for u in cfg.get("installed_units", []):
        root.run(["rm", "-f", f"{UNIT_DIR}/{u}"])
    root.run(["systemctl", "disable", "--now", ENSURE_UNIT, "nas-roms-ensure-nfs.service", SAVES_SYNC_TIMER, SAVES_SYNC_SERVICE])
    root.run(["rm", "-f", f"{UNIT_DIR}/{ENSURE_UNIT}", f"{UNIT_DIR}/nas-roms-ensure-nfs.service", f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}"])
    root.run(["rm", "-rf", SYS_DIR])
    root.run(["systemctl", "daemon-reload"])
    cfg["installed_units"] = []
    cfg["smb_password_saved"] = False
    for s in cfg["shares"]:
        try:
            share_mountpoint(s).rmdir()
        except OSError:
            pass
    if purge_app:
        apps_dir = HOME / ".local" / "share" / "applications"
        desk_dir = Path(sh(["xdg-user-dir", "DESKTOP"]).stdout.strip() or str(HOME / "Desktop"))
        for p in (
            apps_dir / "emunas.desktop",
            apps_dir / "nas-roms.desktop",
            desk_dir / "EmuNAS.desktop",
            desk_dir / "nas-roms.desktop",
        ):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        shutil.rmtree(CONF_DIR, ignore_errors=True)
        shutil.rmtree(HOME / ".local" / "share" / "nas-roms", ignore_errors=True)
    else:
        cfg["shares"] = []
        save_cfg(cfg)
    return purge_app


def get_status(log, cfg: dict):
    protos = protocols_in(cfg)
    st = {
        "nfs": nfs_installed(),
        "cifs": cifs_installed(),
        "protocols": protos,
        "nas": None,
        "shares": {},
        "deps_missing": ("nfs" in protos and not nfs_installed()) or ("smb" in protos and not cifs_installed()),
    }
    host = cfg.get("nas_ip", "").strip()
    if valid_host(host):
        st["nas"] = port_open(host, 2049, 1.2) or port_open(host, 445, 1.2)
    installed = set(cfg.get("installed_units", []))
    for s in cfg["shares"]:
        mp = share_mountpoint(s)
        au = unit_name(mp, "automount")
        applied = au in installed or Path(f"{UNIT_DIR}/{au}").exists()
        mounted = False
        if applied and st["nas"]:
            mounted = trigger_and_verify_mount(s, timeout_sec=12)
        st["shares"][s["id"]] = {"applied": applied, "mounted": mounted}
    return st


# =============================================================================
# Self-Updater (GitHub Releases + Raw Script)
# =============================================================================
def parse_version(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _http_get_bytes(url: str, timeout: float = 8.0, headers: Optional[dict] = None) -> bytes:
    hdrs = {"User-Agent": f"{APP_TITLE}/{VERSION}"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_for_updates(
    log=None,
    timeout: float = 6.0,
    release_api_url: str = GITHUB_RELEASE_API,
    raw_py_url: str = GITHUB_RAW_PY_URL,
) -> dict:
    rel_ver, rel_notes, appimage_url, rel_script_url = "", "", "", ""
    raw_ver = ""
    errs = []

    if release_api_url:
        try:
            raw_json = _http_get_bytes(
                release_api_url,
                timeout=timeout,
                headers={"Accept": "application/vnd.github+json"},
            )
            data = json.loads(raw_json.decode("utf-8"))
            tag = (data.get("tag_name") or "").strip()
            rel_ver = tag.lstrip("vV")
            rel_notes = (data.get("body") or "").strip()
            for asset in data.get("assets", []):
                if asset.get("name") == "EmuNAS-x86_64.AppImage":
                    appimage_url = asset.get("browser_download_url", "")
                    break
            if tag:
                rel_script_url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{tag}/app/emunas_app.py"
        except (OSError, ValueError, urllib.error.URLError) as e:
            errs.append(str(e))

    if raw_py_url:
        try:
            raw_txt = _http_get_bytes(raw_py_url, timeout=timeout).decode("utf-8", errors="replace")
            m = re.search(r'(?m)^VERSION\s*=\s*["\']([^"\']+)["\']', raw_txt)
            if m:
                raw_ver = m.group(1).strip()
        except (OSError, urllib.error.URLError) as e:
            errs.append(str(e))

    if not rel_ver and not raw_ver:
        raise RuntimeError("; ".join(errs) or "Could not reach GitHub.")

    if rel_ver and (not raw_ver or parse_version(rel_ver) >= parse_version(raw_ver)):
        latest_ver = rel_ver
        script_url = rel_script_url or raw_py_url
    else:
        latest_ver = raw_ver
        script_url = raw_py_url
        appimage_url = ""
        rel_notes = ""

    return {
        "current": VERSION,
        "latest": latest_ver,
        "available": parse_version(latest_ver) > parse_version(VERSION),
        "appimage_url": appimage_url,
        "script_url": script_url,
        "notes": rel_notes,
    }


def _check_updates_silent(log=None):
    try:
        return check_for_updates(log=log, timeout=4.0)
    except Exception:  # noqa: BLE001
        return None


def _atomic_write_bytes(dst: Path, data: bytes, mode: int = 0o755):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_upd_", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        tmp_path.write_bytes(data)
        os.chmod(tmp_path, mode)
        os.replace(str(tmp_path), str(dst))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def perform_update(
    log,
    info: Optional[dict] = None,
    target_py_paths: Optional[list] = None,
    target_appimage_paths: Optional[list] = None,
    force_appimage: bool = False,
) -> dict:
    if info is None:
        info = check_for_updates(log=log)

    script_url = info.get("script_url") or GITHUB_RAW_PY_URL
    if log:
        log("emunas_app.py")
    raw_bytes = _http_get_bytes(script_url, timeout=20.0)
    src_text = raw_bytes.decode("utf-8")
    m = re.search(r'(?m)^VERSION\s*=\s*["\']([^"\']+)["\']', src_text)
    if not m:
        raise RuntimeError("Downloaded file is not a valid EmuNAS script.")
    compile(src_text, "emunas_app.py", "exec")
    downloaded_ver = m.group(1).strip()

    updated_files = []
    if target_py_paths is not None:
        py_targets = [Path(p) for p in target_py_paths]
    else:
        share_dir = HOME / ".local" / "share" / "nas-roms"
        py_targets = [share_dir / "emunas_app.py", share_dir / "nas_roms_app.py"]
        cur_file = Path(__file__).resolve()
        if cur_file not in py_targets and cur_file.parent.exists() and os.access(cur_file.parent, os.W_OK):
            py_targets.append(cur_file)

    seen_py = set()
    for dst in py_targets:
        key = os.path.abspath(str(dst))
        if key in seen_py:
            continue
        seen_py.add(key)
        _atomic_write_bytes(dst, raw_bytes, 0o755)
        updated_files.append(str(dst))

    appimage_url = info.get("appimage_url") or ""
    if appimage_url and (force_appimage or (sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64", "amd64"))):
        if log:
            log("EmuNAS-x86_64.AppImage")
        bin_bytes = _http_get_bytes(appimage_url, timeout=60.0)
        if len(bin_bytes) < 1024 or bin_bytes[:4] != b"\x7fELF":
            raise RuntimeError("Downloaded AppImage binary is invalid (missing ELF header).")

        if target_appimage_paths is not None:
            app_targets = [Path(p) for p in target_appimage_paths]
        else:
            cands = []
            env_p = os.environ.get("EMUNAS_APPIMAGE_PATH", "").strip()
            if env_p:
                cands.append(Path(env_p))
            if APPIMAGE_PATH_FILE.is_file():
                fp = APPIMAGE_PATH_FILE.read_text(encoding="utf-8").strip()
                if fp:
                    cands.append(Path(fp))
            app_targets = []
            for c in cands:
                if c not in app_targets and c.parent.is_dir() and os.access(c.parent, os.W_OK):
                    app_targets.append(c)
            if not app_targets and cands:
                app_targets.append(HOME / ".local" / "share" / "nas-roms" / "EmuNAS-x86_64.AppImage")

        for dst in app_targets:
            _atomic_write_bytes(dst, bin_bytes, 0o755)
            updated_files.append(str(dst))

    if target_py_paths is None:
        install_system_icons_and_desktop()

    return {"version": downloaded_ver or info.get("latest", VERSION), "updated_files": updated_files}


# =============================================================================
# Qt Minimalist GUI + Guided Setup Wizard
# =============================================================================
if QtWidgets is not None:

    def set_pill_style(lbl: QtWidgets.QLabel, color: str, bg: str, border: str):
        lbl.setStyleSheet(
            f"background-color:{bg}; border:1px solid {border}; color:{color}; "
            "border-radius:12px; padding:5px 12px; font-size:12px; font-weight:600;"
        )

    class Task(QtCore.QObject):
        _sig_message = Signal(str)
        _sig_ok = Signal(object)
        _sig_fail = Signal(str)
        _sig_finished = Signal()

        message = Signal(str)
        ok = Signal(object)
        fail = Signal(str)
        finished = Signal()

        def __init__(self, fn, args, mutating: bool = True, parent=None):
            super().__init__(parent)
            self.fn, self.args, self.mutating = fn, args, mutating
            self._running = False
            self._cancelled = False
            self._thread = None
            self._sig_message.connect(self._on_msg, Qt.ConnectionType.QueuedConnection)
            self._sig_ok.connect(self._on_ok, Qt.ConnectionType.QueuedConnection)
            self._sig_fail.connect(self._on_fail, Qt.ConnectionType.QueuedConnection)
            self._sig_finished.connect(self._on_fin, Qt.ConnectionType.QueuedConnection)

        def _on_msg(self, m: str):
            if not self._cancelled:
                self.message.emit(m)

        def _on_ok(self, res):
            if not self._cancelled:
                self.ok.emit(res)

        def _on_fail(self, err: str):
            if not self._cancelled:
                self.fail.emit(err)

        def _on_fin(self):
            if not self._cancelled:
                self.finished.emit()

        def start(self):
            self._running = True
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

        def isRunning(self) -> bool:
            return self._running or (self._thread is not None and self._thread.is_alive())

        def wait(self, timeout_ms: int = 1500) -> bool:
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=max(0.0, timeout_ms / 1000.0))
            return not self.isRunning()

        def cancel(self):
            self._cancelled = True

        def _emit_msg(self, m: str):
            if not self._cancelled:
                self._sig_message.emit(str(m))

        def _run(self):
            try:
                res = self.fn(self._emit_msg, *self.args)
                if not self._cancelled:
                    self._sig_ok.emit(res)
            except Exception as e:  # noqa: BLE001
                write_log(traceback.format_exc())
                if not self._cancelled:
                    self._sig_fail.emit(str(e))
            finally:
                self._running = False
                if not self._cancelled:
                    self._sig_finished.emit()

    class InitialSavesDialog(QtWidgets.QDialog):
        """Prompts user on first saves sync whether to upload local saves, download NAS saves, or merge."""

        def __init__(self, parent, tr_fn, share_name: str, app_icon: "QtGui.QIcon" = None):
            super().__init__(parent)
            self.tr_fn = tr_fn
            self.setWindowTitle(tr_fn("saves_init_title"))
            if app_icon is not None:
                self.setWindowIcon(app_icon)
            self.resize(560, 290)

            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(24, 22, 24, 20)
            lay.setSpacing(14)

            title = QtWidgets.QLabel(tr_fn("saves_init_title"))
            title.setObjectName("SectionTitle")
            lay.addWidget(title)

            sub = QtWidgets.QLabel(tr_fn("saves_init_sub").format(name=share_name))
            sub.setObjectName("Muted")
            sub.setWordWrap(True)
            lay.addWidget(sub)

            card = QtWidgets.QFrame()
            card.setObjectName("Card")
            cl = QtWidgets.QVBoxLayout(card)
            cl.setContentsMargins(16, 14, 16, 14)
            cl.setSpacing(10)

            self.r_upload = QtWidgets.QRadioButton(tr_fn("saves_init_upload"))
            self.r_download = QtWidgets.QRadioButton(tr_fn("saves_init_download"))
            self.r_merge = QtWidgets.QRadioButton(tr_fn("saves_init_merge"))
            self.r_merge.setChecked(True)
            cl.addWidget(self.r_upload)
            cl.addWidget(self.r_download)
            cl.addWidget(self.r_merge)
            lay.addWidget(card)

            bot = QtWidgets.QHBoxLayout()
            b_cancel = QtWidgets.QPushButton(tr_fn("cancel"))
            b_cancel.setObjectName("SubtleBtn")
            b_cancel.clicked.connect(self.reject)
            b_ok = QtWidgets.QPushButton(tr_fn("saves_init_continue"))
            b_ok.setObjectName("PrimaryBtn")
            b_ok.clicked.connect(self.accept)
            bot.addWidget(b_cancel)
            bot.addStretch()
            bot.addWidget(b_ok)
            lay.addLayout(bot)

        def selected_direction(self) -> str:
            if self.r_upload.isChecked():
                return "upload"
            if self.r_download.isChecked():
                return "download"
            return "auto"

    def prompt_initial_saves_direction(parent, tr_fn, share_name: str, app_icon=None) -> Optional[str]:
        dlg = InitialSavesDialog(parent, tr_fn, share_name, app_icon=app_icon)
        return dlg.selected_direction() if dlg.exec() else None

    class SetupWizard(QtWidgets.QDialog):
        """Clean 3-step Guided Wizard that keeps MainWindow free of clutter and avoids mutating cfg until accepted."""

        def __init__(self, main, edit_share=None):
            super().__init__(main)
            self.main = main
            self.tr_fn = main.t
            self.setWindowIcon(main.app_icon)
            self.is_edit = edit_share is not None
            self.share = copy.deepcopy(edit_share) if edit_share else new_share(proto="nfs")
            self.tree = {}

            # Draft values (only committed to main.cfg if user completes the wizard)
            self.draft_nas_ip = main.cfg.get("nas_ip", "")
            self.draft_smb_user = main.cfg.get("smb_user", "")
            self.draft_roms_path = main.cfg.get("roms_path") or detect_roms_path()
            self.smb_pass_value = ""
            self.wrote_creds = False

            self.setWindowTitle(self.tr_fn("wiz_edit" if self.is_edit else "wiz_new"))
            self.resize(640, 580)

            root_lay = QtWidgets.QVBoxLayout(self)
            root_lay.setContentsMargins(24, 22, 24, 20)
            root_lay.setSpacing(16)

            self.lbl_step = QtWidgets.QLabel()
            self.lbl_step.setStyleSheet("color:#3b82f6; font-weight:700; font-size:12px; letter-spacing:0.5px;")
            self.lbl_title = QtWidgets.QLabel()
            self.lbl_title.setObjectName("SectionTitle")
            self.lbl_sub = QtWidgets.QLabel()
            self.lbl_sub.setObjectName("Muted")
            self.lbl_sub.setWordWrap(True)

            hdr = QtWidgets.QVBoxLayout()
            hdr.setSpacing(4)
            hdr.addWidget(self.lbl_step)
            hdr.addWidget(self.lbl_title)
            hdr.addWidget(self.lbl_sub)
            root_lay.addLayout(hdr)

            self.stack = QtWidgets.QStackedWidget()
            self.stack.addWidget(self._build_step1_nas())
            self.stack.addWidget(self._build_step2_folder())
            self.stack.addWidget(self._build_step3_systems())
            root_lay.addWidget(self.stack, 1)

            nav = QtWidgets.QHBoxLayout()
            self.b_cancel = QtWidgets.QPushButton(self.tr_fn("cancel"))
            self.b_cancel.setObjectName("SubtleBtn")
            self.b_cancel.clicked.connect(self.reject)

            self.b_back = QtWidgets.QPushButton(self.tr_fn("back"))
            self.b_back.clicked.connect(self.go_back)

            self.b_next = QtWidgets.QPushButton(self.tr_fn("next"))
            self.b_next.setObjectName("PrimaryBtn")
            self.b_next.clicked.connect(self.go_next)

            nav.addWidget(self.b_cancel)
            nav.addStretch()
            nav.addWidget(self.b_back)
            nav.addWidget(self.b_next)
            root_lay.addLayout(nav)

            self.set_step(0)

        def _build_step1_nas(self):
            w = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(14)

            card = QtWidgets.QFrame()
            card.setObjectName("Card")
            fl = QtWidgets.QVBoxLayout(card)
            fl.setContentsMargins(18, 18, 18, 18)
            fl.setSpacing(12)

            lbl_ip = QtWidgets.QLabel(self.tr_fn("lbl_nas_ip"))
            lbl_ip.setStyleSheet("font-weight:600;")
            fl.addWidget(lbl_ip)

            r_ip = QtWidgets.QHBoxLayout()
            self.nas_edit = QtWidgets.QLineEdit(self.draft_nas_ip)
            self.nas_edit.setPlaceholderText(self.tr_fn("ph_nas_ip"))
            b_scan = QtWidgets.QPushButton(self.tr_fn("btn_scan"))
            b_scan.clicked.connect(self.scan_nas)
            r_ip.addWidget(self.nas_edit, 1)
            r_ip.addWidget(b_scan)
            fl.addLayout(r_ip)

            lbl_proto = QtWidgets.QLabel(self.tr_fn("lbl_proto"))
            lbl_proto.setStyleSheet("font-weight:600; margin-top:6px;")
            fl.addWidget(lbl_proto)

            self.r_nfs = QtWidgets.QRadioButton(self.tr_fn("rad_nfs"))
            self.r_smb = QtWidgets.QRadioButton(self.tr_fn("rad_smb"))
            if self.share.get("protocol") == "smb":
                self.r_smb.setChecked(True)
            else:
                self.r_nfs.setChecked(True)
            self.r_nfs.toggled.connect(self._toggle_proto_box)
            fl.addWidget(self.r_nfs)
            fl.addWidget(self.r_smb)

            self.nfs_info_box = QtWidgets.QFrame()
            self.nfs_info_box.setStyleSheet("background-color:#101722; border:1px solid #1f2d40; border-radius:8px; padding:6px;")
            n_lay = QtWidgets.QHBoxLayout(self.nfs_info_box)
            lip = local_ip() or "192.168.1.X"
            n_lbl = QtWidgets.QLabel(self.tr_fn("nfs_hint").format(ip=lip))
            n_lbl.setWordWrap(True)
            b_copy = QtWidgets.QPushButton(self.tr_fn("btn_copy_ip"))
            b_copy.setObjectName("SubtleBtn")
            b_copy.clicked.connect(lambda: QtGui.QGuiApplication.clipboard().setText(lip))
            n_lay.addWidget(n_lbl, 1)
            n_lay.addWidget(b_copy)
            fl.addWidget(self.nfs_info_box)

            self.smb_box = QtWidgets.QWidget()
            s_lay = QtWidgets.QFormLayout(self.smb_box)
            s_lay.setContentsMargins(0, 4, 0, 0)
            self.smb_user = QtWidgets.QLineEdit(self.draft_smb_user)
            self.smb_user.setPlaceholderText(self.tr_fn("smb_user_ph"))
            self.smb_pass = QtWidgets.QLineEdit()
            self.smb_pass.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
            self.smb_pass.setPlaceholderText(
                self.tr_fn("smb_pass_saved") if self.main.cfg.get("smb_password_saved") else self.tr_fn("smb_pass_ph")
            )
            s_lay.addRow(self.tr_fn("smb_user"), self.smb_user)
            s_lay.addRow(self.tr_fn("smb_pass"), self.smb_pass)
            fl.addWidget(self.smb_box)

            lay.addWidget(card)
            lay.addStretch()
            self._toggle_proto_box()
            return w

        def _build_step2_folder(self):
            w = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(12)

            card = QtWidgets.QFrame()
            card.setObjectName("Card")
            fl = QtWidgets.QVBoxLayout(card)
            fl.setContentsMargins(18, 18, 18, 18)
            fl.setSpacing(10)

            lbl_sh = QtWidgets.QLabel(self.tr_fn("lbl_share"))
            lbl_sh.setStyleSheet("font-weight:600;")
            fl.addWidget(lbl_sh)

            r_rem = QtWidgets.QHBoxLayout()
            self.remote_combo = QtWidgets.QComboBox()
            self.remote_combo.setEditable(True)
            self.remote_combo.setCurrentText(self.share.get("remote", ""))
            b_list = QtWidgets.QPushButton(self.tr_fn("btn_list_shares"))
            b_list.clicked.connect(self.fetch_exports)
            r_rem.addWidget(self.remote_combo, 1)
            r_rem.addWidget(b_list)
            fl.addLayout(r_rem)

            lbl_name = QtWidgets.QLabel(self.tr_fn("lbl_label"))
            lbl_name.setStyleSheet("font-weight:600; margin-top:4px;")
            fl.addWidget(lbl_name)
            self.name_edit = QtWidgets.QLineEdit(self.share.get("name", "Emulation"))
            fl.addWidget(self.name_edit)

            lbl_mode = QtWidgets.QLabel(self.tr_fn("lbl_mode"))
            lbl_mode.setStyleSheet("font-weight:600; margin-top:4px;")
            fl.addWidget(lbl_mode)

            self.mode_group = QtWidgets.QButtonGroup(w)
            self.r_mode_emudeck = QtWidgets.QRadioButton(self.tr_fn("mode_emudeck"))
            self.r_mode_mount = QtWidgets.QRadioButton(self.tr_fn("mode_mount"))
            self.mode_group.addButton(self.r_mode_emudeck)
            self.mode_group.addButton(self.r_mode_mount)
            if self.share.get("mode") == "mount":
                self.r_mode_mount.setChecked(True)
            else:
                self.r_mode_emudeck.setChecked(True)
            self.r_mode_mount.toggled.connect(self._toggle_mode_box)
            fl.addWidget(self.r_mode_emudeck)
            fl.addWidget(self.r_mode_mount)

            self.roms_container = QtWidgets.QWidget()
            rc_lay = QtWidgets.QVBoxLayout(self.roms_container)
            rc_lay.setContentsMargins(0, 4, 0, 0)
            rc_lay.setSpacing(6)
            lbl_roms = QtWidgets.QLabel(self.tr_fn("lbl_emudeck"))
            lbl_roms.setStyleSheet("font-weight:600;")
            rc_lay.addWidget(lbl_roms)

            r_roms = QtWidgets.QHBoxLayout()
            self.roms_edit = QtWidgets.QLineEdit(self.draft_roms_path)
            b_pick = QtWidgets.QPushButton(self.tr_fn("btn_change"))
            b_pick.setObjectName("SubtleBtn")
            b_pick.clicked.connect(self.pick_roms_dir)
            r_roms.addWidget(self.roms_edit, 1)
            r_roms.addWidget(b_pick)
            rc_lay.addLayout(r_roms)
            fl.addWidget(self.roms_container)

            self.chk_dolphin = QtWidgets.QCheckBox(self.tr_fn("chk_dolphin"))
            self.chk_dolphin.setChecked(bool(self.share.get("dolphin_place", True)))
            fl.addWidget(self.chk_dolphin)

            self.chk_ro = QtWidgets.QCheckBox(self.tr_fn("chk_ro"))
            self.chk_ro.setChecked(bool(self.share.get("read_only", False)))
            self.chk_ro.setToolTip(self.tr_fn("chk_ro_tip"))
            fl.addWidget(self.chk_ro)

            lay.addWidget(card)
            lay.addStretch()
            self._toggle_mode_box()
            return w

        def _build_step3_systems(self):
            w = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 4, 0, 0)
            lay.setSpacing(10)

            sub_row = QtWidgets.QHBoxLayout()
            sub_lbl = QtWidgets.QLabel(self.tr_fn("lbl_subdir"))
            sub_lbl.setStyleSheet("font-weight:600;")
            self.subdir_combo = QtWidgets.QComboBox()
            self.subdir_combo.setEditable(True)
            self.subdir_combo.currentTextChanged.connect(lambda _: self.populate_systems())
            sub_row.addWidget(sub_lbl)
            sub_row.addWidget(self.subdir_combo, 1)
            lay.addLayout(sub_row)

            flt_row = QtWidgets.QHBoxLayout()
            self.filter_edit = QtWidgets.QLineEdit()
            self.filter_edit.setPlaceholderText(self.tr_fn("ph_filter"))
            self.filter_edit.textChanged.connect(self.filter_systems)
            b_all = QtWidgets.QPushButton(self.tr_fn("btn_all"))
            b_all.setObjectName("SubtleBtn")
            b_all.clicked.connect(lambda: self.mark_all(True))
            b_none = QtWidgets.QPushButton(self.tr_fn("btn_none"))
            b_none.setObjectName("SubtleBtn")
            b_none.clicked.connect(lambda: self.mark_all(False))
            flt_row.addWidget(self.filter_edit, 1)
            flt_row.addWidget(b_all)
            flt_row.addWidget(b_none)
            lay.addLayout(flt_row)

            self.sys_list = QtWidgets.QListWidget()
            lay.addWidget(self.sys_list, 1)

            extra_box = QtWidgets.QFrame()
            extra_box.setObjectName("SubCard")
            el = QtWidgets.QVBoxLayout(extra_box)
            el.setContentsMargins(12, 10, 12, 10)
            el.setSpacing(6)

            lbl_extra = QtWidgets.QLabel(self.tr_fn("lbl_extra_sync"))
            lbl_extra.setStyleSheet("font-weight:600;")
            el.addWidget(lbl_extra)

            self.chk_saves = QtWidgets.QCheckBox(self.tr_fn("chk_sync_saves"))
            self.chk_saves.setChecked(bool(self.share.get("sync_saves", False)))
            self.chk_saves.toggled.connect(self._on_sync_saves_toggled)
            self.chk_bios = QtWidgets.QCheckBox(self.tr_fn("chk_sync_bios"))
            self.chk_bios.setChecked(bool(self.share.get("sync_bios", False)))
            self.chk_media = QtWidgets.QCheckBox(self.tr_fn("chk_sync_media"))
            self.chk_media.setChecked(bool(self.share.get("sync_media", False)))

            self.lbl_saves_ro_note = QtWidgets.QLabel(self.tr_fn("saves_ro_note"))
            self.lbl_saves_ro_note.setWordWrap(True)
            self.lbl_saves_ro_note.setStyleSheet("color:#fcd34d; font-size:11px;")
            self.lbl_saves_ro_note.hide()

            el.addWidget(self.chk_saves)
            el.addWidget(self.chk_bios)
            el.addWidget(self.chk_media)
            el.addWidget(self.lbl_saves_ro_note)
            lay.addWidget(extra_box)
            return w

        def _toggle_proto_box(self):
            is_nfs = self.r_nfs.isChecked()
            self.nfs_info_box.setVisible(is_nfs)
            self.smb_box.setVisible(not is_nfs)

        def _toggle_mode_box(self):
            is_mount = self.r_mode_mount.isChecked()
            self.roms_container.setVisible(not is_mount)
            if self.stack.currentIndex() == 1:
                self.b_next.setText(self.tr_fn("step_2_next_mount" if is_mount else "step_2_next"))

        def _on_sync_saves_toggled(self, checked: bool):
            if checked and self.chk_ro.isChecked():
                self.chk_ro.setChecked(False)
                self.lbl_saves_ro_note.setVisible(True)
            elif not checked:
                self.lbl_saves_ro_note.setVisible(False)

        def _assign_share_id(self):
            if not self.is_edit:
                base = sanitize_id(self.share["name"])
                ids = {x["id"] for x in self.main.cfg["shares"]}
                self.share["id"] = base
                n = 2
                while self.share["id"] in ids:
                    self.share["id"] = f"{base}_{n}"
                    n += 1

        def current_proto(self) -> str:
            return "nfs" if self.r_nfs.isChecked() else "smb"

        def set_step(self, idx: int):
            self.stack.setCurrentIndex(idx)
            self.b_back.setVisible(idx > 0)
            step_keys = [
                ("step_1_kicker", "step_1_title", "step_1_sub", "next"),
                (
                    "step_2_kicker",
                    "step_2_title",
                    "step_2_sub",
                    "step_2_next_mount" if self.r_mode_mount.isChecked() else "step_2_next",
                ),
                ("step_3_kicker", "step_3_title", "step_3_sub", "step_3_next"),
            ]
            k, t, s, n = step_keys[idx]
            self.lbl_step.setText(self.tr_fn(k))
            self.lbl_title.setText(self.tr_fn(t))
            self.lbl_sub.setText(self.tr_fn(s))
            self.b_next.setText(self.tr_fn(n))
            if idx == 1 and not self.remote_combo.currentText().strip():
                QtCore.QTimer.singleShot(100, self.fetch_exports)

        def go_back(self):
            idx = self.stack.currentIndex()
            if idx > 0:
                self.set_step(idx - 1)

        def go_next(self):
            idx = self.stack.currentIndex()
            if idx == 0:
                host = self.nas_edit.text().strip()
                if not valid_host(host):
                    QtWidgets.QMessageBox.warning(self, APP_TITLE, self.tr_fn("err_bad_ip"))
                    return
                self.draft_nas_ip = host
                self.draft_smb_user = self.smb_user.text().strip()
                self.smb_pass_value = self.smb_pass.text()
                self.share["protocol"] = self.current_proto()
                self.set_step(1)
            elif idx == 1:
                rem = self.remote_combo.currentText().strip()
                if not rem:
                    QtWidgets.QMessageBox.warning(self, APP_TITLE, self.tr_fn("err_no_share"))
                    return
                self.share["remote"] = rem
                self.share["name"] = self.name_edit.text().strip() or Path(rem).name or "Emulation"
                self.share["mode"] = "mount" if self.r_mode_mount.isChecked() else "systems"
                self.share["read_only"] = self.chk_ro.isChecked()
                self.share["dolphin_place"] = self.chk_dolphin.isChecked()
                self.draft_roms_path = self.roms_edit.text().strip() or detect_roms_path()
                if not self.main.ensure_root(self):
                    return
                probe_cfg = dict(
                    self.main.cfg,
                    nas_ip=self.draft_nas_ip,
                    smb_user=self.draft_smb_user,
                    roms_path=self.draft_roms_path,
                )
                self.main.run_task(
                    self.tr_fn("probe_busy"),
                    probe_share,
                    (self.main.root, probe_cfg, self.share, self.smb_pass_value),
                    self._on_probed,
                    parent=self,
                )
            elif idx == 2:
                systems = [
                    self.sys_list.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.sys_list.count())
                    if self.sys_list.item(i).checkState() == Qt.CheckState.Checked
                ]
                sync_saves = self.chk_saves.isChecked()
                sync_bios = self.chk_bios.isChecked()
                sync_media = self.chk_media.isChecked()
                if not systems and not (sync_saves or sync_bios or sync_media):
                    QtWidgets.QMessageBox.warning(self, APP_TITLE, self.tr_fn("err_no_sys"))
                    return
                sub = self.subdir_combo.currentText().strip()
                self.share["subdir"] = "" if sub in ("", ".") else sub.strip("/")
                self.share["mode"] = "systems"
                self.share["systems"] = systems
                self.share["sync_saves"] = sync_saves
                self.share["sync_bios"] = sync_bios
                self.share["sync_media"] = sync_media
                if sync_saves:
                    self.share["read_only"] = False
                    if not self.share.get("saves_initialized"):
                        choice = prompt_initial_saves_direction(
                            self,
                            self.tr_fn,
                            self.share["name"],
                            app_icon=self.main.app_icon,
                        )
                        if choice is None:
                            return
                        self.share["initial_saves_direction"] = choice
                else:
                    self.share["saves_initialized"] = False
                    self.share.pop("initial_saves_direction", None)
                self._assign_share_id()
                self.accept()

        def scan_nas(self):
            self.main.run_task(self.tr_fn("scan_busy"), scan_network, (local_ip(),), self._on_scan_done, parent=self)

        def _on_scan_done(self, found: list):
            if not found:
                QtWidgets.QMessageBox.information(self, APP_TITLE, self.tr_fn("scan_none"))
                return
            if len(found) == 1:
                self.nas_edit.setText(found[0]["ip"])
                return
            items = [f"{f['ip']}  {f.get('host') or ''}".strip() for f in found]
            sel, ok = QtWidgets.QInputDialog.getItem(self, APP_TITLE, self.tr_fn("scan_pick"), items, 0, False)
            if ok and sel:
                self.nas_edit.setText(sel.split()[0])

        def fetch_exports(self):
            host = self.draft_nas_ip.strip()
            if not valid_host(host):
                return
            if self.current_proto() == "nfs":
                if not self.main.ensure_root(self):
                    return
                self.main.run_task(
                    self.tr_fn("list_nfs_busy"),
                    list_nfs_exports,
                    (self.main.root, host),
                    self._on_exports,
                    parent=self,
                )
            else:
                self.main.run_task(
                    self.tr_fn("list_smb_busy"),
                    list_smb_shares,
                    (host, self.draft_smb_user, self.smb_pass_value, self.main.cfg.get("lang", "es")),
                    self._on_exports,
                    parent=self,
                )

        def _on_exports(self, items: list):
            cur = self.remote_combo.currentText().strip()
            self.remote_combo.clear()
            self.remote_combo.addItems(items)
            self.remote_combo.setCurrentText(cur if cur in items else (items[0] if items else cur))
            if items and self.name_edit.text().strip() in ("", "Emulation"):
                self.name_edit.setText(Path(self.remote_combo.currentText()).name or "Emulation")

        def pick_roms_dir(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, self.tr_fn("lbl_emudeck"), self.roms_edit.text() or str(HOME))
            if d:
                self.roms_edit.setText(d)

        def _on_probed(self, res: dict):
            self.tree = res["tree"]
            self.share["vers"] = res.get("vers", "")
            if res.get("wrote_creds"):
                self.wrote_creds = True
            if res.get("remote"):
                self.share["remote"] = res["remote"]
                self.remote_combo.setCurrentText(res["remote"])
            if self.share.get("mode") == "mount":
                self.share["subdir"] = ""
                self.share["systems"] = []
                self.share["sync_saves"] = False
                self.share["sync_bios"] = False
                self.share["sync_media"] = False
                self._assign_share_id()
                self.accept()
                return
            keys = list(self.tree.keys())
            guess = "."
            if not any(n.lower() in KNOWN_SYSTEMS for n in self.tree.get(".", [])):
                best = max(keys, key=lambda k: sum(n.lower() in KNOWN_SYSTEMS for n in self.tree[k]))
                if sum(n.lower() in KNOWN_SYSTEMS for n in self.tree[best]) > 0:
                    guess = best
            prev = self.share.get("subdir") or ""
            self.subdir_combo.blockSignals(True)
            self.subdir_combo.clear()
            self.subdir_combo.addItems(keys)
            self.subdir_combo.setCurrentText(prev if prev in keys else guess)
            self.subdir_combo.blockSignals(False)
            self.populate_systems()
            self.set_step(2)

        def populate_systems(self):
            sub = self.subdir_combo.currentText().strip().strip("/") or "."
            names = self.tree.get(sub, []) if self.tree else list(self.share.get("systems", []))
            roms = Path(self.roms_edit.text().strip() or detect_roms_path())
            prev = set(self.share.get("systems", []))
            self.sys_list.clear()
            for n in names:
                in_emu = (roms / n).exists() or (roms / n).is_symlink()
                friendly = SYSTEM_NAMES.get(n.lower(), "")
                text = f"{n}   ·   {friendly}" if friendly else n
                it = QtWidgets.QListWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, n)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                checked = (n in prev) if prev else ((n.lower() not in NON_CONSOLE_DIRS) and (in_emu or n.lower() in KNOWN_SYSTEMS))
                it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self.sys_list.addItem(it)
            self.filter_systems(self.filter_edit.text())

        def filter_systems(self, q: str):
            q = q.strip().lower()
            for i in range(self.sys_list.count()):
                it = self.sys_list.item(i)
                it.setHidden(bool(q) and q not in it.text().lower())

        def mark_all(self, val: bool):
            for i in range(self.sys_list.count()):
                it = self.sys_list.item(i)
                if not it.isHidden():
                    it.setCheckState(Qt.CheckState.Checked if val else Qt.CheckState.Unchecked)

    class SavesDialog(QtWidgets.QDialog):
        """Dialog to sync saves immediately, create manual backups, and restore snapshots."""

        def __init__(self, main, share: dict):
            super().__init__(main)
            self.main = main
            self.share = share
            self.tr_fn = main.t
            self.setWindowIcon(main.app_icon)
            self.setWindowTitle(f"{self.tr_fn('saves_title')} — {share['name']}")
            self.resize(650, 500)

            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(24, 22, 24, 20)
            lay.setSpacing(12)

            lbl_sub = QtWidgets.QLabel(self.tr_fn("saves_sub"))
            lbl_sub.setObjectName("Muted")
            lbl_sub.setWordWrap(True)
            lay.addWidget(lbl_sub)

            paths_card = QtWidgets.QFrame()
            paths_card.setObjectName("SubCard")
            pl = QtWidgets.QVBoxLayout(paths_card)
            pl.setContentsMargins(12, 10, 12, 10)
            local_saves = detect_saves_path(main.cfg)
            nas_saves = _saves_nas_dir(share)
            lbl_paths = QtWidgets.QLabel(
                self.tr_fn("saves_paths").format(local=local_saves, nas=nas_saves, backups=SAVES_BACKUP_DIR)
            )
            lbl_paths.setWordWrap(True)
            lbl_paths.setStyleSheet("font-size:12px; color:#cbd5e1;")
            pl.addWidget(lbl_paths)
            lay.addWidget(paths_card)

            sync_row = QtWidgets.QHBoxLayout()
            b_sync = QtWidgets.QPushButton(self.tr_fn("saves_sync_now"))
            b_sync.setObjectName("PrimaryBtn")
            b_sync.clicked.connect(self.on_sync_now)

            b_up = QtWidgets.QPushButton(self.tr_fn("saves_btn_upload"))
            b_up.clicked.connect(lambda: self.on_directional_sync("upload"))

            b_down = QtWidgets.QPushButton(self.tr_fn("saves_btn_download"))
            b_down.clicked.connect(lambda: self.on_directional_sync("download"))

            sync_row.addWidget(b_sync)
            sync_row.addWidget(b_up)
            sync_row.addWidget(b_down)
            sync_row.addStretch()
            lay.addLayout(sync_row)

            act_row = QtWidgets.QHBoxLayout()
            b_bak = QtWidgets.QPushButton(self.tr_fn("saves_backup_now"))
            b_bak.clicked.connect(self.on_backup_now)

            b_open = QtWidgets.QPushButton(self.tr_fn("saves_open_backups"))
            b_open.setObjectName("SubtleBtn")
            b_open.clicked.connect(lambda: (SAVES_BACKUP_DIR.mkdir(parents=True, exist_ok=True), open_in_file_manager(SAVES_BACKUP_DIR)))

            act_row.addWidget(b_bak)
            act_row.addWidget(b_open)
            act_row.addStretch()
            lay.addLayout(act_row)

            lbl_list = QtWidgets.QLabel(self.tr_fn("saves_list_lbl"))
            lbl_list.setStyleSheet("font-weight:600; margin-top:4px;")
            lay.addWidget(lbl_list)

            self.bak_list = QtWidgets.QListWidget()
            lay.addWidget(self.bak_list, 1)

            bot = QtWidgets.QHBoxLayout()
            b_restore = QtWidgets.QPushButton(self.tr_fn("saves_restore"))
            b_restore.setObjectName("DangerSubtleBtn")
            b_restore.clicked.connect(self.on_restore)
            b_close = QtWidgets.QPushButton("OK")
            b_close.clicked.connect(self.accept)
            bot.addWidget(b_restore)
            bot.addStretch()
            bot.addWidget(b_close)
            lay.addLayout(bot)

            self.refresh_backups()

        def refresh_backups(self):
            self.bak_list.clear()
            items = list_saves_backups(self.main.cfg, require_mounted=True)
            if not items:
                it = QtWidgets.QListWidgetItem(self.tr_fn("saves_none"))
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                self.bak_list.addItem(it)
                return
            for b in items:
                dt_str = datetime.datetime.fromtimestamp(b["mtime"]).strftime("%Y-%m-%d %H:%M:%S")
                kb = max(1, b["size"] // 1024)
                txt = f"{dt_str}   ·   {b['name']}   ({kb} KB · {b['location']})"
                it = QtWidgets.QListWidgetItem(txt)
                it.setData(Qt.ItemDataRole.UserRole, b)
                self.bak_list.addItem(it)

        def _show_sync_result(self, res: dict):
            self.refresh_backups()
            if res["uploaded"] == 0 and res["downloaded"] == 0:
                QtWidgets.QMessageBox.information(self, APP_TITLE, self.tr_fn("saves_sync_uptodate"))
            else:
                QtWidgets.QMessageBox.information(
                    self,
                    APP_TITLE,
                    self.tr_fn("saves_sync_res").format(
                        up=res["uploaded"],
                        down=res["downloaded"],
                        bak=res.get("local_backup") or res.get("backup") or "—",
                        nas_bak=res.get("nas_backup") or "—",
                    ),
                )

        def on_sync_now(self):
            self.main.run_task(
                self.tr_fn("saves_sync_busy"),
                sync_saves_for_share,
                (self.main.cfg, self.share, False, "auto"),
                self._show_sync_result,
                parent=self,
            )

        def on_directional_sync(self, direction: str):
            prompt_key = "saves_confirm_upload" if direction == "upload" else "saves_confirm_download"
            if (
                QtWidgets.QMessageBox.question(self, APP_TITLE, self.tr_fn(prompt_key))
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return
            self.main.run_task(
                self.tr_fn("saves_sync_busy"),
                sync_saves_for_share,
                (self.main.cfg, self.share, True, direction),
                self._show_sync_result,
                parent=self,
            )

        def on_backup_now(self):
            def _do_backup(log):
                local_saves = detect_saves_path(self.main.cfg)
                nas_root = None
                nas_bak = None
                if trigger_and_verify_mount(self.share, timeout_sec=8):
                    nas_root = _saves_nas_backups_dir(self.share)
                    nas_bak = create_nas_saves_backup(
                        _saves_nas_dir(self.share),
                        nas_root,
                        share_id=self.share["id"],
                        reason="manual",
                    )
                loc_bak = create_saves_backup(local_saves, nas_root, reason="manual")
                return loc_bak or nas_bak

            def _done(path):
                self.refresh_backups()
                if path is None:
                    QtWidgets.QMessageBox.information(
                        self,
                        APP_TITLE,
                        self.tr_fn("saves_backup_empty").format(path=detect_saves_path(self.main.cfg)),
                    )
                else:
                    QtWidgets.QMessageBox.information(self, APP_TITLE, self.tr_fn("saves_backup_ok").format(path=path))

            self.main.run_task(self.tr_fn("saves_backup_busy"), _do_backup, (), _done, parent=self)

        def on_restore(self):
            cur = self.bak_list.currentItem()
            data = cur.data(Qt.ItemDataRole.UserRole) if cur else None
            if not data:
                QtWidgets.QMessageBox.information(self, APP_TITLE, self.tr_fn("saves_pick_first"))
                return
            if (
                QtWidgets.QMessageBox.question(
                    self,
                    APP_TITLE,
                    self.tr_fn("saves_restore_confirm").format(name=data["name"]),
                )
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return

            def _done(count):
                self.refresh_backups()
                QtWidgets.QMessageBox.information(self, APP_TITLE, self.tr_fn("saves_restore_ok").format(count=count))

            self.main.run_task(
                self.tr_fn("saves_restore_busy"),
                restore_saves_backup,
                (self.main.cfg, data["path"]),
                _done,
                parent=self,
            )

    class SrmGuideDialog(QtWidgets.QDialog):
        """Manual instructions for Steam ROM Manager plus optional parser export/import."""

        def __init__(self, main):
            super().__init__(main)
            self.main = main
            self.tr_fn = main.t
            self.setWindowIcon(main.app_icon)
            self.setWindowTitle(self.tr_fn("srm_title"))
            self.resize(670, 530)

            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(24, 22, 24, 20)
            lay.setSpacing(14)

            browser = QtWidgets.QTextBrowser()
            browser.setOpenExternalLinks(False)
            browser.setHtml(self.tr_fn("srm_guide_html"))
            lay.addWidget(browser, 1)

            box = QtWidgets.QFrame()
            box.setObjectName("SubCard")
            bl = QtWidgets.QVBoxLayout(box)
            bl.setContentsMargins(14, 12, 14, 12)
            bl.setSpacing(10)

            row_sh = QtWidgets.QHBoxLayout()
            row_sh.addWidget(QtWidgets.QLabel(self.tr_fn("srm_share_lbl")))
            self.share_combo = QtWidgets.QComboBox()
            shares = sorted(main.cfg.get("shares", []), key=lambda x: 0 if x.get("mode", "systems") == "systems" else 1)
            for s in shares:
                self.share_combo.addItem(s["name"], s)
            row_sh.addWidget(self.share_combo, 1)
            bl.addLayout(row_sh)

            row_btn = QtWidgets.QHBoxLayout()
            b_exp = QtWidgets.QPushButton(self.tr_fn("srm_export"))
            b_exp.clicked.connect(self.on_export)
            b_imp = QtWidgets.QPushButton(self.tr_fn("srm_import"))
            b_imp.clicked.connect(self.on_import)
            b_close = QtWidgets.QPushButton("OK")
            b_close.setObjectName("PrimaryBtn")
            b_close.clicked.connect(self.accept)
            row_btn.addWidget(b_exp)
            row_btn.addWidget(b_imp)
            row_btn.addStretch()
            row_btn.addWidget(b_close)
            bl.addLayout(row_btn)

            lay.addWidget(box)

        def _selected_share(self):
            s = self.share_combo.currentData()
            if not s:
                QtWidgets.QMessageBox.warning(self, APP_TITLE, self.tr_fn("srm_no_share"))
                return None
            return s

        def on_export(self):
            s = self._selected_share()
            if not s:
                return
            if not SRM_CONFIG_FILE.is_file():
                QtWidgets.QMessageBox.warning(
                    self, APP_TITLE, self.tr_fn("srm_not_found_local").format(path=SRM_CONFIG_FILE)
                )
                return

            def _do_export(log):
                if not trigger_and_verify_mount(s, timeout_sec=15):
                    raise RuntimeError(f"NAS share «{s['name']}» is not mounted.")
                return export_srm_config(log, s)

            self.main.run_task(
                self.tr_fn("srm_export"),
                _do_export,
                (),
                lambda dst: QtWidgets.QMessageBox.information(
                    self, APP_TITLE, self.tr_fn("srm_export_ok").format(path=dst)
                ),
                parent=self,
            )

        def on_import(self):
            s = self._selected_share()
            if not s:
                return
            if (
                QtWidgets.QMessageBox.question(self, APP_TITLE, self.tr_fn("srm_import_confirm"))
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return

            def _do_import(log):
                if not trigger_and_verify_mount(s, timeout_sec=15):
                    raise RuntimeError(f"NAS share «{s['name']}» is not mounted.")
                src = _srm_nas_dir(s) / "userConfigurations.json"
                if not src.is_file():
                    raise RuntimeError(self.tr_fn("srm_not_found_nas").format(path=src))
                return import_srm_config(log, s)

            self.main.run_task(
                self.tr_fn("srm_import"),
                _do_import,
                (),
                lambda _: QtWidgets.QMessageBox.information(self, APP_TITLE, self.tr_fn("srm_import_ok")),
                parent=self,
            )

    class MainWindow(QtWidgets.QMainWindow):
        """Minimalist home window showing only synced folders, live status, and guided actions."""

        def __init__(self, app_icon: "QtGui.QIcon", single=None):
            super().__init__()
            self.app_icon = app_icon
            self.single = single
            self.setWindowIcon(app_icon)
            self.cfg = load_cfg()
            self.root = Root()
            self.tasks = []
            self.status = None
            self.first_run_checked = False
            self.update_checked = False
            self.pending_update = None

            self.setWindowTitle(APP_TITLE)
            self.resize(740, 500)
            self.build_ui()
            self.retranslate_ui()
            QtCore.QTimer.singleShot(200, self.refresh_status)

        def t(self, key: str) -> str:
            lang = self.cfg.get("lang", "es")
            return TEXT.get(lang, TEXT["es"]).get(key, key)

        def build_ui(self):
            central = QtWidgets.QWidget()
            self.setCentralWidget(central)
            lay = QtWidgets.QVBoxLayout(central)
            lay.setContentsMargins(24, 22, 24, 20)
            lay.setSpacing(16)

            hdr = QtWidgets.QHBoxLayout()
            title_col = QtWidgets.QVBoxLayout()
            title_col.setSpacing(2)
            lbl_title = QtWidgets.QLabel(APP_TITLE)
            lbl_title.setObjectName("Title")
            self.lbl_sub = QtWidgets.QLabel()
            self.lbl_sub.setObjectName("Muted")
            title_col.addWidget(lbl_title)
            title_col.addWidget(self.lbl_sub)
            hdr.addLayout(title_col, 1)

            self.b_update = QtWidgets.QPushButton()
            self.b_update.setObjectName("SubtleBtn")
            self.b_update.setFixedHeight(28)
            self.b_update.clicked.connect(self.on_check_updates)
            hdr.addWidget(self.b_update, 0, Qt.AlignmentFlag.AlignVCenter)

            self.b_lang = QtWidgets.QPushButton()
            self.b_lang.setObjectName("SubtleBtn")
            self.b_lang.setFixedHeight(28)
            self.b_lang.clicked.connect(self.toggle_language)
            hdr.addWidget(self.b_lang, 0, Qt.AlignmentFlag.AlignVCenter)

            self.nas_pill = QtWidgets.QLabel()
            set_pill_style(self.nas_pill, "#8b98a9", "#161d28", "#263244")
            hdr.addWidget(self.nas_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            lay.addLayout(hdr)

            self.banner = QtWidgets.QLabel()
            self.banner.setWordWrap(True)
            self.banner.setStyleSheet(
                "background-color:#2c1d11; color:#fcd34d; border:1px solid #b45309; padding:10px 14px; border-radius:10px;"
            )
            self.banner.hide()
            lay.addWidget(self.banner)

            self.scroll = QtWidgets.QScrollArea()
            self.scroll.setWidgetResizable(True)
            self.cards_container = QtWidgets.QWidget()
            self.cards_layout = QtWidgets.QVBoxLayout(self.cards_container)
            self.cards_layout.setContentsMargins(0, 0, 0, 0)
            self.cards_layout.setSpacing(10)
            self.scroll.setWidget(self.cards_container)
            lay.addWidget(self.scroll, 1)

            bot = QtWidgets.QHBoxLayout()
            bot.setSpacing(10)

            self.b_add = QtWidgets.QPushButton()
            self.b_add.setObjectName("PrimaryBtn")
            self.b_add.clicked.connect(self.on_add_share)

            self.b_repair = QtWidgets.QPushButton()
            self.b_repair.clicked.connect(self.on_repair)

            self.b_srm = QtWidgets.QPushButton()
            self.b_srm.setObjectName("SubtleBtn")
            self.b_srm.clicked.connect(self.on_srm_guide)

            self.b_uninstall = QtWidgets.QPushButton()
            self.b_uninstall.setObjectName("DangerSubtleBtn")
            self.b_uninstall.clicked.connect(self.on_uninstall)

            bot.addWidget(self.b_add)
            bot.addWidget(self.b_repair)
            bot.addWidget(self.b_srm)
            bot.addStretch()
            bot.addWidget(self.b_uninstall)
            lay.addLayout(bot)

        def toggle_language(self):
            self.cfg["lang"] = "en" if self.cfg.get("lang") == "es" else "es"
            save_cfg(self.cfg)
            self.retranslate_ui()

        def retranslate_ui(self):
            self.lbl_sub.setText(self.t("subtitle"))
            self.b_lang.setText("EN" if self.cfg.get("lang") == "es" else "ES")
            self.b_add.setText(self.t("btn_add"))
            self.b_repair.setText(self.t("btn_repair"))
            self.b_repair.setToolTip(self.t("btn_repair_tip"))
            self.b_srm.setText(self.t("btn_srm_guide"))
            self.b_uninstall.setText(self.t("btn_uninstall"))
            self._update_version_btn()
            self._update_nas_pill_and_banner()
            self.render_shares()

        def _update_version_btn(self):
            if self.pending_update and self.pending_update.get("available"):
                self.b_update.setText(self.t("btn_update_avail").format(ver=self.pending_update["latest"]))
                self.b_update.setStyleSheet(
                    "background-color:#2563eb; border:1px solid #3b82f6; color:#ffffff; "
                    "border-radius:8px; padding:4px 10px; font-size:12px; font-weight:600;"
                )
            else:
                self.b_update.setText(self.t("btn_update").format(ver=VERSION))
                self.b_update.setStyleSheet("")

        def _update_nas_pill_and_banner(self):
            if self.status is None:
                self.nas_pill.setText(self.t("checking"))
                set_pill_style(self.nas_pill, "#8b98a9", "#161d28", "#263244")
                return

            nas_ip = self.cfg.get("nas_ip", "").strip()
            if not nas_ip:
                self.nas_pill.setText(self.t("unconfigured"))
                set_pill_style(self.nas_pill, "#8b98a9", "#161d28", "#263244")
            elif self.status["nas"]:
                self.nas_pill.setText(self.t("nas_online").format(ip=nas_ip))
                set_pill_style(self.nas_pill, "#34d399", "#0d2821", "#10b981")
            else:
                self.nas_pill.setText(self.t("nas_offline").format(ip=nas_ip))
                set_pill_style(self.nas_pill, "#fb7185", "#2c1219", "#f43f5e")

            if self.status.get("deps_missing"):
                self.banner.setText(self.t("banner_deps"))
                self.banner.show()
            else:
                self.banner.hide()

        def render_shares(self):
            while self.cards_layout.count():
                item = self.cards_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

            shares = self.cfg.get("shares", [])
            self.b_repair.setVisible(len(shares) > 0)
            self.b_uninstall.setVisible(len(shares) > 0 or bool(self.cfg.get("installed_units")))

            if not shares:
                empty = QtWidgets.QFrame()
                empty.setObjectName("Card")
                el = QtWidgets.QVBoxLayout(empty)
                el.setContentsMargins(32, 42, 32, 42)
                el.setSpacing(12)
                el.setAlignment(Qt.AlignmentFlag.AlignCenter)

                t = QtWidgets.QLabel(self.t("empty_title"))
                t.setObjectName("SectionTitle")
                t.setAlignment(Qt.AlignmentFlag.AlignCenter)

                s = QtWidgets.QLabel(self.t("empty_sub"))
                s.setObjectName("Muted")
                s.setAlignment(Qt.AlignmentFlag.AlignCenter)
                s.setWordWrap(True)

                b = QtWidgets.QPushButton(self.t("empty_btn"))
                b.setObjectName("PrimaryBtn")
                b.setFixedWidth(260)
                b.clicked.connect(self.on_add_share)

                el.addWidget(t)
                el.addWidget(s)
                el.addSpacing(6)
                el.addWidget(b, 0, Qt.AlignmentFlag.AlignCenter)
                self.cards_layout.addWidget(empty)
                return

            for idx, sh_cfg in enumerate(shares):
                card = QtWidgets.QFrame()
                card.setObjectName("ShareCard")
                cl = QtWidgets.QHBoxLayout(card)
                cl.setContentsMargins(18, 16, 18, 16)
                cl.setSpacing(14)

                info_col = QtWidgets.QVBoxLayout()
                info_col.setSpacing(4)

                top_row = QtWidgets.QHBoxLayout()
                top_row.setSpacing(10)
                name_lbl = QtWidgets.QLabel(sh_cfg["name"])
                name_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#f8fafc;")

                st_info = (self.status or {}).get("shares", {}).get(sh_cfg["id"], {})
                if st_info.get("mounted"):
                    badge_txt, badge_css = self.t("st_synced"), "color:#34d399; font-weight:600; font-size:12px;"
                elif self.status is None:
                    badge_txt, badge_css = self.t("st_checking"), "color:#8b98a9; font-size:12px;"
                else:
                    badge_txt, badge_css = self.t("st_disconnected"), "color:#f87171; font-weight:600; font-size:12px;"

                badge = QtWidgets.QLabel(badge_txt)
                badge.setStyleSheet(badge_css)
                top_row.addWidget(name_lbl)
                top_row.addWidget(badge)
                if sh_cfg.get("mode") == "mount":
                    tag_d = QtWidgets.QLabel(self.t("badge_dolphin"))
                    tag_d.setStyleSheet(
                        "background-color:#172554; border:1px solid #1d4ed8; color:#93c5fd; "
                        "border-radius:8px; padding:1px 7px; font-size:11px; font-weight:600;"
                    )
                    top_row.addWidget(tag_d)
                if sh_cfg.get("read_only") and not sh_cfg.get("sync_saves"):
                    tag_ro = QtWidgets.QLabel(self.t("badge_ro"))
                    tag_ro.setStyleSheet(
                        "background-color:#2c1d11; border:1px solid #b45309; color:#fcd34d; "
                        "border-radius:8px; padding:1px 7px; font-size:11px; font-weight:600;"
                    )
                    top_row.addWidget(tag_ro)
                top_row.addStretch()
                info_col.addLayout(top_row)

                rem_path = f"{self.cfg.get('nas_ip', '')}:{sh_cfg['remote']}"
                if sh_cfg.get("subdir"):
                    rem_path += f"/{sh_cfg['subdir']}"

                mode = sh_cfg.get("mode", "systems")
                if mode == "systems":
                    sys_list = sh_cfg.get("systems", [])
                    sys_preview = ", ".join(sys_list[:6]) + (
                        self.t("more_suffix").format(n=len(sys_list) - 6) if len(sys_list) > 6 else ""
                    )
                    detail_line = self.t("consoles_line").format(count=len(sys_list), preview=sys_preview)
                    extras = [
                        lbl
                        for flag, lbl in (("sync_saves", "Saves"), ("sync_bios", "BIOS"), ("sync_media", "Media"))
                        if sh_cfg.get(flag)
                    ]
                    if extras:
                        detail_line += "  ·  + " + ", ".join(extras)
                elif mode == "folder":
                    detail_line = self.t("folder_line").format(target=sh_cfg.get("target", ""))
                else:
                    detail_line = self.t("mount_line").format(mp=share_mountpoint(sh_cfg))

                sub_lbl = QtWidgets.QLabel(f"{PROTO_LABEL[sh_cfg['protocol']]}  ·  {rem_path}\n{detail_line}")
                sub_lbl.setObjectName("Muted")
                sub_lbl.setWordWrap(True)
                info_col.addWidget(sub_lbl)

                cl.addLayout(info_col, 1)

                btn_col = QtWidgets.QHBoxLayout()
                btn_col.setSpacing(6)

                if sh_cfg.get("sync_saves"):
                    b_saves = QtWidgets.QPushButton(self.t("btn_saves"))
                    b_saves.setObjectName("SubtleBtn")
                    b_saves.clicked.connect(lambda _=False, s=sh_cfg: self.on_open_saves(s))
                    btn_col.addWidget(b_saves)

                b_open = QtWidgets.QPushButton(self.t("btn_open"))
                b_open.setObjectName("SubtleBtn")
                b_open.clicked.connect(lambda _=False, s=sh_cfg: open_in_file_manager(share_source_dir(s)))

                b_edit = QtWidgets.QPushButton(self.t("btn_config"))
                b_edit.setObjectName("SubtleBtn")
                b_edit.clicked.connect(lambda _=False, i=idx: self.on_edit_share(i))

                b_del = QtWidgets.QPushButton(self.t("btn_remove"))
                b_del.setObjectName("DangerSubtleBtn")
                b_del.clicked.connect(lambda _=False, i=idx: self.on_remove_share(i))

                btn_col.addWidget(b_open)
                btn_col.addWidget(b_edit)
                btn_col.addWidget(b_del)
                cl.addLayout(btn_col)

                self.cards_layout.addWidget(card)

            self.cards_layout.addStretch()

        def refresh_status(self):
            t = Task(get_status, (copy.deepcopy(self.cfg),), mutating=False)
            self.tasks.append(t)
            t.ok.connect(self.on_status_ready)
            t.finished.connect(lambda: t in self.tasks and self.tasks.remove(t))
            t.start()

        def on_status_ready(self, st: dict):
            self.status = st
            self._update_nas_pill_and_banner()
            self.render_shares()

            if not self.first_run_checked:
                self.first_run_checked = True
                if not st["nfs"]:
                    QtCore.QTimer.singleShot(150, self.prompt_first_run_deps)

            if not self.update_checked:
                self.update_checked = True
                QtCore.QTimer.singleShot(400, self.check_updates_silently)

        def prompt_first_run_deps(self):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setWindowIcon(self.app_icon)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Information)
            msg.setText(self.t("first_run_title"))
            msg.setInformativeText(self.t("first_run_body"))
            b_yes = msg.addButton(self.t("first_run_yes"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            msg.addButton(self.t("later"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()
            if msg.clickedButton() == b_yes and self.ensure_root():
                self.run_task(
                    self.t("installing_deps"),
                    ensure_deps,
                    (self.root, {"nfs", "smb"}, True),
                    lambda _: self.refresh_status(),
                )

        def set_busy(self, busy: bool):
            for b in (self.b_add, self.b_repair, self.b_srm, self.b_update, self.b_uninstall):
                b.setEnabled(not busy)

        def run_task(self, title: str, fn, args: tuple, on_ok=None, parent=None):
            parent = parent or self
            dlg = QtWidgets.QProgressDialog(title, None, 0, 0, parent)
            dlg.setWindowTitle(APP_TITLE)
            dlg.setWindowIcon(self.app_icon)
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.setMinimumWidth(420)
            dlg.show()
            self.set_busy(True)
            t = Task(fn, args, mutating=True)
            self.tasks.append(t)

            def message(m):
                write_log(m)
                dlg.setLabelText(f"{title}\n\n{m}")

            def finish():
                dlg.close()
                self.set_busy(False)
                if t in self.tasks:
                    self.tasks.remove(t)

            def ok(res):
                finish()
                if on_ok:
                    on_ok(res)

            def fail(err):
                finish()
                write_log("ERROR: " + err)
                QtWidgets.QMessageBox.critical(parent, APP_TITLE, err)

            t.message.connect(message)
            t.ok.connect(ok)
            t.fail.connect(fail)
            t.start()

        def ensure_root(self, parent=None) -> bool:
            parent = parent or self
            if self.root.ready() or self.root.check_nopasswd():
                return True
            if has_password() is False:
                r = QtWidgets.QMessageBox.question(
                    parent,
                    APP_TITLE,
                    self.t("sudo_create").format(user=USER),
                )
                if r != QtWidgets.QMessageBox.StandardButton.Yes:
                    return False
                if shutil.which("konsole"):
                    subprocess.run(["konsole", "--nofork", "-e", "bash", "-c", 'passwd; echo; read -rp "Enter..." _'])
                else:
                    return False
            for _ in range(3):
                pw, ok = QtWidgets.QInputDialog.getText(
                    parent,
                    APP_TITLE,
                    self.t("sudo_prompt").format(user=USER),
                    QtWidgets.QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return False
                if self.root.validate(pw):
                    return True
                QtWidgets.QMessageBox.warning(parent, APP_TITLE, self.t("sudo_wrong"))
            return False

        def _commit_wizard_draft(self, wiz: SetupWizard):
            self.cfg["nas_ip"] = wiz.draft_nas_ip
            self.cfg["smb_user"] = wiz.draft_smb_user
            self.cfg["roms_path"] = wiz.draft_roms_path
            if wiz.wrote_creds:
                self.cfg["smb_password_saved"] = True

        def _on_applied(self, res: dict, show_ok_dialog: bool = False):
            self.refresh_status()
            bad = [n for n, ok in res.get("results", []) if not ok]
            errs = res.get("errors", [])
            if bad or errs:
                details = "\n".join(([f"• {n}" for n in bad] + [f"• {e}" for e in errs]))
                QtWidgets.QMessageBox.warning(self, APP_TITLE, self.t("apply_warn").format(details=details))
            elif show_ok_dialog:
                QtWidgets.QMessageBox.information(self, APP_TITLE, self.t("repair_ok"))

        def on_add_share(self):
            wiz = SetupWizard(self)
            if wiz.exec():
                self._commit_wizard_draft(wiz)
                self.cfg["shares"].append(wiz.share)
                save_cfg(self.cfg)
                if self.ensure_root():
                    self.run_task(
                        self.t("sync_busy"),
                        apply_config,
                        (self.root, self.cfg, wiz.smb_pass_value),
                        lambda res: self._on_applied(res),
                    )

        def on_edit_share(self, index: int):
            wiz = SetupWizard(self, edit_share=self.cfg["shares"][index])
            if wiz.exec():
                self._commit_wizard_draft(wiz)
                self.cfg["shares"][index] = wiz.share
                save_cfg(self.cfg)
                if self.ensure_root():
                    self.run_task(
                        self.t("update_busy"),
                        apply_config,
                        (self.root, self.cfg, wiz.smb_pass_value),
                        lambda res: self._on_applied(res),
                    )

        def on_remove_share(self, index: int):
            s = self.cfg["shares"][index]
            if (
                QtWidgets.QMessageBox.question(self, APP_TITLE, self.t("rm_confirm").format(name=s["name"]))
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return
            if not self.ensure_root():
                return
            del self.cfg["shares"][index]
            save_cfg(self.cfg)
            self.run_task(
                self.t("update_busy"),
                apply_config,
                (self.root, self.cfg, None),
                lambda res: self._on_applied(res),
            )

        def check_updates_silently(self):
            t = Task(_check_updates_silent, (), mutating=False)
            self.tasks.append(t)
            t.ok.connect(self._on_silent_update_checked)
            t.finished.connect(lambda: t in self.tasks and self.tasks.remove(t))
            t.start()

        def _on_silent_update_checked(self, info):
            if isinstance(info, dict) and info.get("available"):
                self.pending_update = info
                self._update_version_btn()

        def on_check_updates(self):
            if self.pending_update and self.pending_update.get("available"):
                self._prompt_and_install_update(self.pending_update)
                return
            self.run_task(self.t("upd_checking"), check_for_updates, (), self._on_manual_update_checked)

        def _on_manual_update_checked(self, info: dict):
            if info.get("available"):
                self.pending_update = info
                self._update_version_btn()
                self._prompt_and_install_update(info)
            else:
                QtWidgets.QMessageBox.information(self, APP_TITLE, self.t("upd_uptodate").format(ver=VERSION))

        def _prompt_and_install_update(self, info: dict):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setWindowIcon(self.app_icon)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Information)
            msg.setText(self.t("upd_avail_title").format(ver=info["latest"]))
            body = self.t("upd_avail_body").format(cur=VERSION, new=info["latest"])
            notes = (info.get("notes") or "").strip()
            if notes:
                body += "\n\n" + notes[:500]
            msg.setInformativeText(body)
            b_yes = msg.addButton(self.t("upd_install_btn"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            msg.addButton(self.t("cancel"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()
            if msg.clickedButton() == b_yes:
                self.run_task(
                    self.t("upd_busy").format(ver=info["latest"]),
                    perform_update,
                    (info,),
                    self._on_update_installed,
                )

        def _on_update_installed(self, res: dict):
            self.pending_update = None
            ver = res.get("version", VERSION)
            if (
                QtWidgets.QMessageBox.question(self, APP_TITLE, self.t("upd_done").format(ver=ver))
                == QtWidgets.QMessageBox.StandardButton.Yes
            ):
                self._restart_app()

        def _restart_app(self):
            for t in list(self.tasks):
                if t.isRunning():
                    t.wait(1000)
            if self.single is not None:
                self.single.cleanup()
            launcher = HOME / ".local" / "share" / "nas-roms" / "lanzador.sh"
            if launcher.is_file():
                os.execv(str(launcher), [str(launcher)])
            else:
                os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])

        def on_open_saves(self, sh_cfg: dict):
            SavesDialog(self, sh_cfg).exec()

        def on_srm_guide(self):
            SrmGuideDialog(self).exec()

        def on_repair(self):
            if not self.ensure_root():
                return
            self.run_task(
                self.t("repair_busy"),
                repair,
                (self.root, self.cfg),
                lambda res: self._on_applied(res, show_ok_dialog=True),
            )

        def on_uninstall(self):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setWindowIcon(self.app_icon)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            msg.setText(self.t("uninst_title"))
            msg.setInformativeText(self.t("uninst_body"))
            b_mounts = msg.addButton(self.t("uninst_mounts"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            b_purge = msg.addButton(self.t("uninst_purge"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            b_cancel = msg.addButton(self.t("cancel"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()

            clicked = msg.clickedButton()
            if clicked == b_cancel or clicked not in (b_mounts, b_purge):
                return
            purge = clicked == b_purge
            if not self.ensure_root():
                return

            def done(purged):
                if purged:
                    QtWidgets.QMessageBox.information(self, APP_TITLE, self.t("uninst_done"))
                    QtWidgets.QApplication.quit()
                else:
                    self.refresh_status()

            self.run_task(self.t("uninst_busy"), uninstall, (self.root, self.cfg, purge), done)

        def closeEvent(self, e):
            if any(t.isRunning() and t.mutating for t in self.tasks):
                QtWidgets.QMessageBox.warning(self, APP_TITLE, self.t("wait_close"))
                e.ignore()
                return
            for t in list(self.tasks):
                t.cancel()
                if t.isRunning():
                    t.wait(300)
            if self.single is not None:
                self.single.cleanup()
            e.accept()


# =============================================================================
# CLI & Single Instance Lock
# =============================================================================
def run_cli(args) -> int:
    cfg = load_cfg()
    if args.status:
        st = get_status(print, cfg)
        print(f"=== {APP_TITLE} v{VERSION} ===")
        print(f"NAS Host:     {cfg.get('nas_ip') or '(not set)'}")
        print(f"NAS Online:   {'YES' if st['nas'] else 'NO'}")
        print(f"NFS Client:   {'Installed' if st['nfs'] else 'Missing'}")
        print(f"SMB Client:   {'Installed' if st['cifs'] else 'Missing'}")
        for s in cfg.get("shares", []):
            info = st["shares"].get(s["id"], {})
            state = "MOUNTED" if info.get("mounted") else "UNMOUNTED"
            print(f"  - {s['name']} ({s['remote']}): {state}")
        return 0

    if args.update:
        try:
            info = check_for_updates(print)
            if not info.get("available"):
                print(f"{APP_TITLE} is already up to date (v{VERSION}).")
                return 0
            print(f"Updating {APP_TITLE} from v{VERSION} to v{info['latest']}...")
            res = perform_update(print, info)
            print(f"Updated successfully to v{res['version']}.")
            return 0
        except Exception as e:  # noqa: BLE001
            print(f"Update failed: {e}", file=sys.stderr)
            return 1

    if args.sync_saves:
        shares = [s for s in cfg.get("shares", []) if s.get("sync_saves")]
        if not shares:
            return 0
        host = cfg.get("nas_ip", "").strip()
        if not valid_host(host) or not (port_open(host, 2049, 1.5) or port_open(host, 445, 1.5)):
            write_log("Auto saves sync skipped: NAS unreachable.")
            return 0
        rc = 0
        for s in shares:
            try:
                res = sync_saves_for_share(print, cfg, s)
                msg = f"Saves sync ({s['name']}): +{res['uploaded']} up, +{res['downloaded']} down"
                print(msg)
                write_log(msg)
            except Exception as e:  # noqa: BLE001
                err = f"Saves sync error ({s['name']}): {e}"
                print(err, file=sys.stderr)
                write_log(err)
                rc = 1
        return rc

    root = Root()
    if not root.check_nopasswd():
        pw = getpass.getpass(f"[sudo] password for {USER}: ")
        if not root.validate(pw):
            print("Invalid sudo password.", file=sys.stderr)
            return 1
    if args.repair:
        repair(print, root, cfg)
    elif args.apply:
        apply_config(print, root, cfg, None)
    elif args.uninstall:
        uninstall(print, root, cfg, purge_app=False)
    return 0


class SingleInstance:
    """Ensures only one GUI instance runs per user; focuses the existing window if launched again."""

    def __init__(self):
        self.lock_path = f"/tmp/emunas-{UID}.lock"
        self.sock_path = f"/tmp/emunas-{UID}.sock"
        self.lock_file = None
        self.server = None
        self.timer = None

    def try_acquire_or_raise(self) -> bool:
        self.lock_file = open(self.lock_path, "w", encoding="utf-8")
        try:
            fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(1.0)
                    client.connect(self.sock_path)
                    client.sendall(b"RAISE\n")
            except OSError:
                pass
            return False

        try:
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.server.bind(self.sock_path)
            self.server.listen(5)
            self.server.setblocking(False)
        except OSError:
            self.server = None
        return True

    def watch_window(self, window: "QtWidgets.QMainWindow"):
        if self.server is None or QtCore is None:
            return
        self.timer = QtCore.QTimer(window)
        self.timer.setInterval(250)

        def check_incoming():
            if self.server is None:
                return
            try:
                conn, _ = self.server.accept()
                with conn:
                    window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized | Qt.WindowState.WindowActive)
                    window.show()
                    window.raise_()
                    window.activateWindow()
            except (BlockingIOError, OSError):
                pass

        self.timer.timeout.connect(check_incoming)
        self.timer.start()

    def cleanup(self):
        try:
            if self.timer is not None:
                self.timer.stop()
                self.timer = None
        except RuntimeError:
            self.timer = None
        try:
            if self.server:
                self.server.close()
                self.server = None
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            if self.lock_file:
                self.lock_file.close()
                self.lock_file = None
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} — NAS ROMs Mounter for EmuDeck & SteamOS")
    parser.add_argument("--status", action="store_true", help="Show current mount status")
    parser.add_argument("--update", action="store_true", help="Check and install EmuNAS updates from GitHub")
    parser.add_argument("--sync-saves", action="store_true", help="Backup and sync EmuDeck saves with mounted NAS")
    parser.add_argument("--repair", action="store_true", help="Repair packages and remount")
    parser.add_argument("--apply", action="store_true", help="Apply saved configuration")
    parser.add_argument("--uninstall", action="store_true", help="Remove mounts and restore EmuDeck folders")
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {VERSION}")
    args = parser.parse_args()

    if os.geteuid() == 0:
        print("Please run EmuNAS as your normal user (e.g. deck), not as root.")
        sys.exit(1)

    if args.status or args.update or args.sync_saves or args.repair or args.apply or args.uninstall:
        sys.exit(run_cli(args))

    if QtWidgets is None:
        print("Error: PySide6 or PyQt6 is required for the graphical interface.", file=sys.stderr)
        sys.exit(1)

    single = SingleInstance()
    if not single.try_acquire_or_raise():
        sys.exit(0)

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setDesktopFileName(APP_ID)
    app.setStyleSheet(MINIMAL_QSS)
    app.aboutToQuit.connect(single.cleanup)

    icon = create_app_icon()
    app.setWindowIcon(icon)
    install_system_icons_and_desktop()

    w = MainWindow(icon, single=single)
    single.watch_window(w)
    w.show()
    rc = app.exec()
    single.cleanup()
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except OSError:
        pass
    os._exit(rc)


if __name__ == "__main__":
    main()
