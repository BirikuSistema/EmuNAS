#!/usr/bin/env python3
"""
EmuNAS — NAS ROMs Mounter for EmuDeck & SteamOS
================================================
Open-source graphical & CLI tool to mount NAS shares (NFS / SMB) on SteamOS
and seamlessly link emulation ROM/BIOS folders into EmuDeck / ES-DE.

Compatible with any NAS:
  Synology (DSM), UGREEN (UGOS), QNAP (QTS/QuTS), TrueNAS, Unraid,
  OpenMediaVault, CasaOS, or any Linux/Windows/macOS NFS/SMB server.

License: MIT
"""
import argparse
import concurrent.futures
import copy
import datetime
import getpass
import ipaddress
import json
import locale
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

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
VERSION = "3.0.0"

HOME = Path.home()
USER = os.environ.get("USER") or getpass.getuser()
UID, GID = os.getuid(), os.getgid()
CONF_DIR = HOME / ".config" / "nas-roms"
CONF_FILE = CONF_DIR / "config.json"
LOG_FILE = CONF_DIR / "nas-roms.log"
MOUNT_BASE = HOME / "mounts" / "NAS"

SYS_DIR = "/etc/nas-roms"
ENSURE_SCRIPT = f"{SYS_DIR}/ensure-deps.sh"
PKG_FILE = f"{SYS_DIR}/packages"
CRED_FILE = f"{SYS_DIR}/smb-credentials"
ENSURE_UNIT = "nas-roms-ensure-deps.service"
UNIT_DIR = "/etc/systemd/system"

# Friendly console names for EmuDeck / ES-DE folders
SYSTEM_NAMES = {
    "3do": "3DO Interactive Multiplayer",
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
    "cps1": "Capcom Play System I",
    "cps2": "Capcom Play System II",
    "cps3": "Capcom Play System III",
    "dos": "MS-DOS",
    "dreamcast": "Sega Dreamcast",
    "fbneo": "FinalBurn Neo",
    "fds": "Famicom Disk System",
    "gameandwatch": "Nintendo Game & Watch",
    "gamegear": "Sega Game Gear",
    "gb": "Nintendo Game Boy",
    "fba": "FinalBurn Alpha",
    "gba": "Nintendo Game Boy Advance",
    "gbc": "Nintendo Game Boy Color",
    "gc": "Nintendo GameCube",
    "gamecube": "Nintendo GameCube",
    "genesis": "Sega Genesis / Mega Drive",
    "intellivision": "Mattel Intellivision",
    "jaguar": "Atari Jaguar",
    "lynx": "Atari Lynx",
    "mame": "MAME Arcade",
    "mastersystem": "Sega Master System",
    "megadrive": "Sega Mega Drive",
    "model2": "Sega Model 2",
    "model3": "Sega Model 3",
    "msx": "MSX",
    "msx2": "MSX2",
    "n64": "Nintendo 64",
    "naomi": "Sega NAOMI",
    "naomi2": "Sega NAOMI 2",
    "nds": "Nintendo DS",
    "neogeo": "SNK Neo Geo",
    "neogeocd": "SNK Neo Geo CD",
    "nes": "Nintendo Entertainment System (NES)",
    "ngp": "Neo Geo Pocket",
    "ngpc": "Neo Geo Pocket Color",
    "openbor": "OpenBOR",
    "pc88": "NEC PC-8800",
    "pc98": "NEC PC-9800",
    "pcengine": "NEC PC Engine / TurboGrafx-16",
    "pcenginecd": "NEC PC Engine CD",
    "pico8": "PICO-8",
    "ports": "PC Ports",
    "ps2": "Sony PlayStation 2",
    "ps3": "Sony PlayStation 3",
    "ps4": "Sony PlayStation 4",
    "psp": "Sony PlayStation Portable (PSP)",
    "psvita": "Sony PlayStation Vita",
    "psx": "Sony PlayStation (PS1)",
    "saturn": "Sega Saturn",
    "scummvm": "ScummVM",
    "sega32x": "Sega 32X",
    "segacd": "Sega CD / Mega-CD",
    "sg-1000": "Sega SG-1000",
    "snes": "Super Nintendo (SNES)",
    "supergrafx": "NEC SuperGrafx",
    "switch": "Nintendo Switch",
    "tg16": "TurboGrafx-16",
    "tg-cd": "TurboGrafx-CD",
    "tic80": "TIC-80",
    "vectrex": "Vectrex",
    "virtualboy": "Nintendo Virtual Boy",
    "wii": "Nintendo Wii",
    "wiiu": "Nintendo Wii U",
    "wonderswan": "Bandai WonderSwan",
    "wonderswancolor": "Bandai WonderSwan Color",
    "x68000": "Sharp X68000",
    "xbox": "Microsoft Xbox",
    "xbox360": "Microsoft Xbox 360",
    "zxspectrum": " Sinclair ZX Spectrum",
}
KNOWN_SYSTEMS = set(SYSTEM_NAMES.keys())

NFS_VERSIONS = ["4.2", "4.1", "4", "3"]
SMB_VERSIONS = ["", "3.1.1", "3.0", "2.1"]
PROTO_LABEL = {"nfs": "NFS", "smb": "SMB"}

# =============================================================================
# Internationalization (ES / EN)
# =============================================================================
STRINGS = {
    "es": {
        "subtitle": "Monta tus ROMs y BIOS desde cualquier NAS en SteamOS y EmuDeck",
        "tab_main": "1 · Configuración y Carpetas",
        "tab_links": "2 · Sistemas Enlazados",
        "tab_guide": "3 · Guía según tu NAS",
        "tab_log": "4 · Registro",
        "status_nfs": "Cliente NFS",
        "status_smb": "Cliente SMB",
        "status_nas": "NAS en red",
        "status_boot": "Autoarranque",
        "status_mounts": "Montadas",
        "status_links": "Enlaces",
        "btn_refresh": "⟳ Estado",
        "card_conn": "Servidor NAS y Rutas Locales",
        "card_conn_sub": "Compatible con Synology, UGREEN, QNAP, TrueNAS, Unraid, OMV y cualquier servidor NFS/SMB.",
        "lbl_nas_host": "IP o Hostname del NAS:",
        "ph_nas_host": "Ej. 192.168.1.50 o synology.local",
        "btn_scan": "🔎 Buscar en la red",
        "lbl_local_ip": "IP de este dispositivo:",
        "ph_local_ip": "Detectada automáticamente",
        "btn_copy": "📋 Copiar IP",
        "lbl_roms_path": "Carpeta ROMs (EmuDeck):",
        "btn_detect": "Autodetectar",
        "btn_open": "📂 Abrir",
        "card_smb": "Credenciales SMB / CIFS (Opcional — solo si usas SMB)",
        "lbl_smb_user": "Usuario SMB:",
        "ph_smb_user": "Deja en blanco para invitado (guest) o si solo usas NFS",
        "lbl_smb_pass": "Contraseña SMB:",
        "ph_smb_pass_saved": "•••••••• (guardada en /etc/nas-roms; escribe para cambiarla)",
        "ph_smb_pass_empty": "Contraseña del usuario en el NAS",
        "smb_note": "Nota: NFS no utiliza usuario ni contraseña (el NAS autoriza directamente la IP de tu dispositivo). "
                    "Si usas SMB, las credenciales se guardan en /etc/nas-roms con permisos exclusivos de root (0600).",
        "card_shares": "Carpetas del NAS a Montar",
        "card_shares_sub": "Añade una o varias carpetas compartidas (por ejemplo, ROMs de emulación, BIOS, capturas...).",
        "col_name": "Nombre",
        "col_proto": "Protocolo",
        "col_remote": "Ruta en el NAS",
        "col_mode": "Integración",
        "col_status": "Estado",
        "btn_add_share": "＋ Añadir carpeta",
        "btn_edit_share": "✎ Editar",
        "btn_open_share": "📂 Abrir montaje",
        "btn_del_share": "🗑 Quitar",
        "empty_shares": "Aún no has añadido ninguna carpeta del NAS.\n"
                        "Pulsa «＋ Añadir carpeta» para conectar tus ROMs o BIOS.",
        "btn_apply": "✔  Guardar y Aplicar Configuración",
        "btn_repair": "🛠  Reparar (Post-actualización SteamOS)",
        "btn_uninstall": "Desinstalar",
        "mode_systems": "Consolas → EmuDeck",
        "mode_folder": "Carpeta completa → Ruta",
        "mode_mount": "Solo montar",
        "st_mounted": "● Montada",
        "st_unmounted": "○ No montada",
        "st_pending": "◌ Pendiente de aplicar",
        "banner_fix": "⚠️ Se ha detectado que falta algún componente (habitual tras actualizar SteamOS). "
                      "Pulsa «🛠 Reparar» abajo para restaurarlo en un clic.",
        "banner_offline": "⚠️ El NAS no responde en la red. Verifica que esté encendido y en la misma red local.",
        "links_header": "Enlaces simbólicos activos hacia el NAS",
        "links_sub": "Tus carpetas locales originales nunca se borran: se guardan en 'roms_backup_nas' y se restauran si desinstalas.",
        "col_link_sys": "Sistema / Carpeta",
        "col_link_local": "Ruta en EmuDeck",
        "col_link_target": "Ruta destino en el NAS",
        "col_link_state": "Estado",
        "btn_copy_log": "📋 Copiar registro",
        "btn_clear_log": "Limpiar vista",
        "dlg_new_title": "Añadir carpeta del NAS",
        "dlg_edit_title": "Editar carpeta «{name}»",
        "dlg_lbl_name": "Nombre identificador:",
        "dlg_lbl_proto": "Protocolo de red:",
        "dlg_proto_nfs": "NFS  (Recomendado — más rápido en Linux/SteamOS, sin contraseñas)",
        "dlg_proto_smb": "SMB / CIFS  (Compatible con Windows/Samba, usa usuario y contraseña)",
        "dlg_lbl_remote": "Carpeta en el NAS:",
        "dlg_btn_list": "📋 Listar carpetas del NAS",
        "dlg_btn_explore": "🔍  Conectar al NAS y explorar contenido",
        "dlg_lbl_subdir": "Subcarpeta raíz:",
        "dlg_mode_group": "¿Cómo quieres integrar esta carpeta?",
        "dlg_mode_sys": "Enlazar subcarpetas de consolas (snes, ps2, switch, gc…) dentro de EmuDeck",
        "dlg_mode_fld": "Enlazar toda la carpeta en una ruta específica (ej. ~/Emulation/bios)",
        "dlg_mode_mnt": "Solo montarla en ~/mounts/NAS/… sin crear enlaces",
        "dlg_sys_group": "Selecciona las consolas a sincronizar desde el NAS",
        "dlg_filter_ph": "🔎 Filtrar consolas (ej. switch, ps2, gamecube, snes…)",
        "dlg_btn_emudeck": "Solo EmuDeck",
        "dlg_btn_all": "Todas",
        "dlg_btn_none": "Ninguna",
        "dlg_sys_hint": "Pulsa «Conectar al NAS y explorar contenido» para cargar las carpetas.",
        "dlg_cancel": "Cancelar",
        "dlg_accept": "Aceptar carpeta",
    },
    "en": {
        "subtitle": "Mount your ROMs & BIOS from any NAS on SteamOS and EmuDeck",
        "tab_main": "1 · Setup & Shares",
        "tab_links": "2 · Linked Systems",
        "tab_guide": "3 · NAS Setup Guide",
        "tab_log": "4 · Activity Log",
        "status_nfs": "NFS Client",
        "status_smb": "SMB Client",
        "status_nas": "NAS Online",
        "status_boot": "Autoboot",
        "status_mounts": "Mounted",
        "status_links": "Symlinks",
        "btn_refresh": "⟳ Status",
        "card_conn": "NAS Server & Local Paths",
        "card_conn_sub": "Works with Synology, UGREEN, QNAP, TrueNAS, Unraid, OMV, and any NFS/SMB server.",
        "lbl_nas_host": "NAS IP or Hostname:",
        "ph_nas_host": "e.g. 192.168.1.50 or synology.local",
        "btn_scan": "🔎 Scan Network",
        "lbl_local_ip": "This device's IP:",
        "ph_local_ip": "Auto-detected",
        "btn_copy": "📋 Copy IP",
        "lbl_roms_path": "EmuDeck ROMs Path:",
        "btn_detect": "Auto-detect",
        "btn_open": "📂 Open",
        "card_smb": "SMB / CIFS Credentials (Optional — only if using SMB)",
        "lbl_smb_user": "SMB Username:",
        "ph_smb_user": "Leave blank for guest or if only using NFS",
        "lbl_smb_pass": "SMB Password:",
        "ph_smb_pass_saved": "•••••••• (saved in /etc/nas-roms; type to change)",
        "ph_smb_pass_empty": "NAS user password",
        "smb_note": "Note: NFS does not use a username/password (your NAS authorizes this device's IP address). "
                    "For SMB, credentials are stored in /etc/nas-roms with root-only permissions (0600).",
        "card_shares": "NAS Shared Folders",
        "card_shares_sub": "Add one or multiple shared folders (e.g. Emulation ROMs, BIOS, saves, media...).",
        "col_name": "Name",
        "col_proto": "Protocol",
        "col_remote": "NAS Path",
        "col_mode": "Integration",
        "col_status": "Status",
        "btn_add_share": "＋ Add Share",
        "btn_edit_share": "✎ Edit",
        "btn_open_share": "📂 Open Mount",
        "btn_del_share": "🗑 Remove",
        "empty_shares": "No NAS folders added yet.\n"
                        "Click «＋ Add Share» to connect your ROMs or BIOS.",
        "btn_apply": "✔  Save & Apply Configuration",
        "btn_repair": "🛠  Repair (After SteamOS Update)",
        "btn_uninstall": "Uninstall",
        "mode_systems": "Systems → EmuDeck",
        "mode_folder": "Full Folder → Path",
        "mode_mount": "Mount Only",
        "st_mounted": "● Mounted",
        "st_unmounted": "○ Unmounted",
        "st_pending": "◌ Pending apply",
        "banner_fix": "⚠️ Missing system component detected (common after a SteamOS update). "
                      "Click «🛠 Repair» below to restore everything in one click.",
        "banner_offline": "⚠️ NAS is not responding on the network. Check that it is powered on and on the same LAN.",
        "links_header": "Active Symbolic Links to NAS",
        "links_sub": "Your original local folders are never deleted: they are backed up to 'roms_backup_nas' and restored on uninstall.",
        "col_link_sys": "System / Folder",
        "col_link_local": "Local EmuDeck Path",
        "col_link_target": "Target NAS Path",
        "col_link_state": "Status",
        "btn_copy_log": "📋 Copy Log",
        "btn_clear_log": "Clear View",
        "dlg_new_title": "Add NAS Shared Folder",
        "dlg_edit_title": "Edit Share «{name}»",
        "dlg_lbl_name": "Display Name:",
        "dlg_lbl_proto": "Network Protocol:",
        "dlg_proto_nfs": "NFS  (Recommended — faster on Linux/SteamOS, IP-based auth)",
        "dlg_proto_smb": "SMB / CIFS  (Windows/Samba compatible, user/password auth)",
        "dlg_lbl_remote": "NAS Share Path:",
        "dlg_btn_list": "📋 List NAS Shares",
        "dlg_btn_explore": "🔍  Connect to NAS & Load Folders",
        "dlg_lbl_subdir": "Root Subfolder:",
        "dlg_mode_group": "How should this folder be integrated?",
        "dlg_mode_sys": "Link console subfolders (snes, ps2, switch, gc…) into EmuDeck ROMs",
        "dlg_mode_fld": "Link the entire folder to a custom path (e.g. ~/Emulation/bios)",
        "dlg_mode_mnt": "Mount only in ~/mounts/NAS/… without creating symlinks",
        "dlg_sys_group": "Select console folders to link from NAS",
        "dlg_filter_ph": "🔎 Filter consoles (e.g. switch, ps2, gamecube, snes…)",
        "dlg_btn_emudeck": "EmuDeck Only",
        "dlg_btn_all": "Select All",
        "dlg_btn_none": "None",
        "dlg_sys_hint": "Click «Connect to NAS & Load Folders» to inspect directories.",
        "dlg_cancel": "Cancel",
        "dlg_accept": "Save Share",
    },
}


def detect_default_lang() -> str:
    loc = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower()
    if not loc:
        try:
            loc = (locale.getlocale()[0] or "").lower()
        except Exception:
            loc = ""
    return "en" if loc.startswith("en") else "es"


# =============================================================================
# Modern Minimalist Dark Stylesheet (QSS)
# =============================================================================
MODERN_QSS = """
QMainWindow, QDialog {
    background-color: #0b0f17;
    color: #e2e8f0;
    font-family: "Inter", "Noto Sans", "Segoe UI", "Cantarell", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #e2e8f0;
}
QFrame#Card {
    background-color: #131b26;
    border: 1px solid #1f2b3d;
    border-radius: 10px;
}
QFrame#HeaderBar {
    background-color: #111823;
    border: 1px solid #1e293b;
    border-radius: 10px;
}
QFrame#StatusBarCard {
    background-color: #111823;
    border: 1px solid #1e293b;
    border-radius: 8px;
}
QLabel#CardTitle {
    font-size: 15px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#CardSub {
    font-size: 12px;
    color: #94a3b8;
}
QLabel#StatusPill {
    background-color: #182232;
    border: 1px solid #26354d;
    border-radius: 12px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #1f2b3d;
    border-radius: 10px;
    background-color: #0e141f;
    top: -1px;
}
QTabBar::tab {
    background-color: #131b26;
    color: #94a3b8;
    border: 1px solid #1f2b3d;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 9px 18px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1e293b;
    color: #38bdf8;
    border-color: #2d3f59;
}
QTabBar::tab:hover:!selected {
    background-color: #182230;
    color: #e2e8f0;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #0b1018;
    border: 1px solid #28364a;
    border-radius: 7px;
    padding: 7px 10px;
    color: #f1f5f9;
    selection-background-color: #2563eb;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #38bdf8;
    background-color: #0d131d;
}
QLineEdit:disabled, QComboBox:disabled {
    background-color: #111620;
    color: #64748b;
    border-color: #1b2432;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #131b26;
    border: 1px solid #2d3f59;
    selection-background-color: #2563eb;
    color: #f1f5f9;
    padding: 4px;
}
QPushButton {
    background-color: #1e293b;
    border: 1px solid #2e3f59;
    border-radius: 7px;
    padding: 7px 14px;
    color: #f1f5f9;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #26354d;
    border-color: #3b5275;
}
QPushButton:pressed {
    background-color: #17202e;
}
QPushButton:disabled {
    background-color: #131a24;
    border-color: #1c2636;
    color: #475569;
}
QPushButton#PrimaryBtn {
    background-color: #0284c7;
    border: 1px solid #38bdf8;
    color: #ffffff;
    font-size: 14px;
    font-weight: 700;
    padding: 10px 20px;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0369a1;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #1e293b;
    border-color: #334155;
    color: #64748b;
}
QPushButton#AccentBtn {
    background-color: #1d4ed8;
    border: 1px solid #3b82f6;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#AccentBtn:hover {
    background-color: #2563eb;
}
QPushButton#DangerBtn {
    background-color: #1f161b;
    border: 1px solid #4c232e;
    color: #fda4af;
}
QPushButton#DangerBtn:hover {
    background-color: #3b1822;
    border-color: #e11d48;
    color: #ffe4e6;
}
QTableWidget, QListWidget {
    background-color: #0b1018;
    alternate-background-color: #0f1622;
    border: 1px solid #222f42;
    border-radius: 8px;
    gridline-color: #192332;
    outline: none;
}
QTableWidget::item, QListWidget::item {
    padding: 6px 8px;
    border-bottom: 1px solid #151e2b;
}
QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #1e3a5f;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #131b26;
    color: #94a3b8;
    font-weight: 700;
    font-size: 12px;
    border: none;
    border-bottom: 1px solid #243247;
    padding: 8px;
}
QGroupBox {
    background-color: #131b26;
    border: 1px solid #1f2b3d;
    border-radius: 9px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 700;
    color: #cbd5e1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QRadioButton, QCheckBox {
    spacing: 8px;
}
QScrollBar:vertical {
    background: #0b1018;
    width: 10px;
    margin: 0;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #28364a;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #38bdf8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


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
    return any(os.access(p, os.X_OK) for p in (f"/usr/bin/{name}", f"/usr/sbin/{name}", f"/sbin/{name}"))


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
    """Accepts both IPv4 addresses (192.168.1.50) and hostnames (nas.local, synology)."""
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
        # Fallback pure-python systemd path escaping for non-systemd test environments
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
    return sh(["systemctl", "is-enabled", unit]).stdout.strip() == "enabled"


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


def friendly_error(err: str, proto: str, steam_ip: str) -> str:
    e = err.lower()
    lip = steam_ip or local_ip() or "192.168.x.x"
    if "access denied" in e or ("permission denied" in e and proto == "nfs"):
        msg = (
            f"El NAS ha rechazado el permiso NFS para este dispositivo ({lip}).\n\n"
            f"Cómo solucionarlo en tu NAS:\n"
            f"• Autoriza la IP {lip} (o toda tu red local {'.'.join(lip.split('.')[:3])}.0/24) en los Permisos NFS de la carpeta.\n"
            f"• Activa permisos de Lectura/Escritura.\n"
            f"• En 'Squash' / 'Mapeo de usuarios', elige «Asignar todos los usuarios a admin/root» (all_squash)."
        )
    elif "permission denied" in e or "error(13)" in e or "logon failure" in e:
        msg = (
            "El NAS ha rechazado el usuario o la contraseña SMB, o ese usuario no tiene permisos de lectura/escritura "
            "sobre la carpeta compartida."
        )
    elif "no such file" in e or "error(2)" in e or "bad network name" in e:
        msg = (
            "El NAS indica que la carpeta compartida no existe o no tiene activado el protocolo seleccionado.\n\n"
            "• Si usas NFS: verifica en tu NAS que la carpeta tiene Permisos NFS habilitados.\n"
            "• Usa el botón «📋 Listar carpetas del NAS» para ver las rutas exactas exportadas."
        )
    elif "no route" in e or "timed out" in e or "connection refused" in e or "unreachable" in e or "error(115)" in e:
        msg = (
            "No se puede contactar con el NAS en la red.\n\n"
            "• Comprueba que el NAS está encendido y en la misma red local (no en una red Wi-Fi de invitados).\n"
            "• Verifica que el servicio NFS (puerto 2049) o SMB (puerto 445) está activo en el panel del NAS."
        )
    else:
        msg = "No se pudo montar la carpeta del NAS."

    detail = err.strip()
    if detail:
        msg += f"\n\nDetalle técnico del sistema:\n{detail}"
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
        cfg["lang"] = "es"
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
    }


def share_mountpoint(s: dict) -> Path:
    return MOUNT_BASE / s["id"]


def share_source_dir(s: dict) -> Path:
    sub = (s.get("subdir") or "").strip("/")
    return share_mountpoint(s) / sub if sub and sub != "." else share_mountpoint(s)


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
    if s["protocol"] == "nfs":
        o = "_netdev,rw,exec,noatime,soft,timeo=150,retrans=3"
        if v:
            o += f",vers={v}"
        if v == "3":
            o += ",nolock"
        if probe:
            o += ",retry=0"
        return o
    if guest_smb:
        o = f"_netdev,rw,exec,guest,uid={UID},gid={GID},file_mode=0775,dir_mode=0775,iocharset=utf8"
    else:
        o = f"_netdev,rw,exec,credentials={CRED_FILE},uid={UID},gid={GID},file_mode=0775,dir_mode=0775,iocharset=utf8"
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
# Systemd & Self-Healing Templates
# =============================================================================
ENSURE_SCRIPT_CONTENT = r"""#!/bin/bash
# Installed by EmuNAS (https://github.com/)
# Automatically reinstalls nfs-utils / cifs-utils if wiped by a SteamOS update.
PKGS=$(cat /etc/nas-roms/packages 2>/dev/null)
[ -z "$PKGS" ] && PKGS="nfs-utils"

has() { [ -x "/usr/bin/$1" ] || [ -x "/usr/sbin/$1" ] || [ -x "/sbin/$1" ]; }
missing=""
for p in $PKGS; do
    case "$p" in
        nfs-utils)  has mount.nfs  || missing="$missing $p" ;;
        cifs-utils) has mount.cifs || missing="$missing $p" ;;
    esac
done
if [ -z "$missing" ]; then
    echo "$(date '+%F %T') Dependencies OK ($PKGS)"
    exit 0
fi
echo "$(date '+%F %T') Missing:$missing -> reinstalling"

RO_ENABLED=0
if command -v steamos-readonly >/dev/null 2>&1; then
    steamos-readonly status 2>/dev/null | grep -qi '^enabled' && RO_ENABLED=1
    steamos-readonly disable || true
fi
restore_ro() { if [ "$RO_ENABLED" = 1 ]; then steamos-readonly enable; fi; }
trap restore_ro EXIT

pacman-key --init
pacman-key --populate archlinux holo 2>/dev/null || pacman-key --populate archlinux

ok=1
for i in $(seq 1 12); do
    if pacman -Sy --noconfirm --needed $missing; then ok=0; break; fi
    echo "Attempt $i failed (waiting for network...). Retrying in 5s..."
    sleep 5
done
exit $ok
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
StandardOutput=append:/var/log/nas-roms-ensure-deps.log
StandardError=append:/var/log/nas-roms-ensure-deps.log

[Install]
WantedBy=multi-user.target
"""


def _esc_unit(v: str) -> str:
    return v.replace("%", "%%")


def mount_unit_content(nas_ip: str, s: dict, guest_smb: bool = False) -> str:
    return f"""# Generated by {APP_TITLE} - do not edit manually.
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


# =============================================================================
# Background Operations (first parameter is always `log` callback)
# =============================================================================
def scan_network(log, steam_ip: str):
    base_ip = steam_ip if valid_ip(steam_ip or "") else local_ip()
    if not base_ip:
        raise RuntimeError("No se pudo detectar la dirección IP de red local.")
    net = ipaddress.IPv4Network(f"{base_ip}/24", strict=False)
    log(f"Escaneando {net} en busca de servidores NFS (2049) y SMB (445)…")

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
    res = [{"ip": f[0], "nfs": f[1], "smb": f[2], "host": n} for f, n in zip(found, names)]
    log(f"Servidores encontrados: {len(res)}")
    return res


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
        log("Instalando / verificando paquetes en SteamOS: " + ", ".join(pk) + "…")
        r = root.run([ENSURE_SCRIPT], timeout=900)
        if r.returncode != 0:
            raise RuntimeError(
                "No se pudieron instalar los paquetes necesarios. Comprueba tu conexión a Internet.\n\n"
                + (r.stdout + r.stderr)[-800:]
            )
    if not nfs_installed() or ("smb" in protocols and not cifs_installed()):
        raise RuntimeError("Los paquetes cliente NFS/SMB siguen sin estar disponibles. Revisa la pestaña Registro.")
    log("Dependencias del sistema listas.")


def write_credentials(root: Root, user: str, password: str):
    if "\n" in user or "\n" in password:
        raise RuntimeError("El usuario o la contraseña SMB no pueden contener saltos de línea.")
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
    log(f"Consultando exportaciones NFS en {nas}…")
    r = sh([showmount, "-e", "--no-headers", nas], timeout=15)
    exports = [_parse_showmount_line(l) for l in r.stdout.splitlines() if _parse_showmount_line(l)]
    if exports:
        return exports

    # Fallback for NFSv4-only servers where rpcbind/mountd (port 111/20048) is closed:
    # Try mounting the NFSv4 pseudo-root '/' temporarily and listing its directories.
    log("showmount no devolvió lista (¿servidor solo NFSv4?). Explorando raíz NFSv4…")
    mp = MOUNT_BASE / ".explorar_root"
    mp.mkdir(parents=True, exist_ok=True)
    if is_net_mounted(mp):
        root.run(["umount", "-l", str(mp)])
    for v in ("4.2", "4.1", "4"):
        rm = root.run(["mount", "-t", "nfs", "-o", f"ro,soft,timeo=80,retrans=2,vers={v},retry=0", f"{nas}:/", str(mp)], timeout=25)
        if rm.returncode == 0:
            try:
                found = []
                for e in sorted(os.scandir(mp), key=lambda x: x.name.lower()):
                    if e.is_dir(follow_symlinks=False) and not ignored_dir(e.name):
                        found.append("/" + e.name)
                        # If it's /volume1 or /export, also list 1 level deeper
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
        "El NAS no ha devuelto la lista automática de carpetas NFS.\n\n"
        "Puedes escribir la ruta directamente:\n"
        "• UGREEN / Synology: /volume1/Emulation\n"
        "• QNAP: /Emulation o /share/Emulation\n"
        "• TrueNAS: /mnt/pool/Emulation\n"
        "• OpenMediaVault: /export/Emulation\n\n"
        + (r.stderr.strip() or "")
    )


def list_smb_shares(log, nas_ip: str, user: str, password: str):
    nas = nas_ip.strip()
    if not shutil.which("smbclient"):
        raise RuntimeError(
            "La utilidad opcional 'smbclient' no está instalada en el sistema.\n"
            "Escribe directamente el nombre de la carpeta compartida (ej. Emulation) y pulsa "
            "«Conectar al NAS y explorar contenido»."
        )
    env = dict(os.environ, PASSWD=password or "")
    cmd = ["smbclient", "-g", "-L", f"//{nas}"]
    if user:
        cmd += ["-U", user]
    else:
        cmd += ["-N"]
    r = sh(cmd, timeout=20, env=env)
    shares = [l.split("|")[1] for l in r.stdout.splitlines() if l.startswith("Disk|")]
    if not shares:
        raise RuntimeError(friendly_error(r.stdout + r.stderr, "smb", ""))
    return [s for s in shares if not s.endswith("$")]


def scan_tree(base: Path, max_entries=500) -> dict:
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
    count = 0
    for d1 in tree["."]:
        tree[d1] = subdirs(base / d1)
        for d2 in tree[d1]:
            count += 1
            if count > max_entries:
                return tree
            tree[f"{d1}/{d2}"] = subdirs(base / d1 / d2)
    return tree


def _nfs_path_candidates(raw_remote: str) -> list:
    """Generates smart candidate export paths for Synology, UGREEN, QNAP, OMV, TrueNAS, and NFSv4 pseudo-roots."""
    r = raw_remote.strip().rstrip("/")
    if not r.startswith("/"):
        r = "/" + r
    cands = [r]

    # If user/showmount gave /volume1/Foo, /export/Foo, /share/Foo -> also try /Foo (for NFSv4 fsid=0 roots)
    m = re.match(r"^/(?:volume\d+|export|share|mnt/[^/]+)/(.+)$", r)
    if m:
        short = "/" + m.group(1).lstrip("/")
        if short not in cands:
            cands.append(short)
    else:
        # If user gave /Foo, also try common NAS volume prefixes
        bare = r.lstrip("/")
        for prefix in ("/volume1", "/export", "/share"):
            alt = f"{prefix}/{bare}"
            if alt not in cands:
                cands.append(alt)
    return cands


def probe_share(log, root: Root, cfg: dict, share: dict, smb_password: str):
    nas = cfg["nas_ip"].strip()
    ensure_deps(log, root, protocols_in(cfg) | {share["protocol"]})
    port = 2049 if share["protocol"] == "nfs" else 445
    if not port_open(nas, port, 2.0):
        raise RuntimeError(
            f"El servidor NAS ({nas}) no responde en el puerto {port} ({PROTO_LABEL[share['protocol']]}).\n"
            "Comprueba que el NAS esté encendido y que el servicio NFS/SMB esté habilitado."
        )
    guest_smb = False
    if share["protocol"] == "smb":
        if not cfg.get("smb_user"):
            guest_smb = True
        elif smb_password:
            write_credentials(root, cfg["smb_user"], smb_password)
        elif root.run(["test", "-f", CRED_FILE]).returncode != 0:
            raise RuntimeError("Introduce la contraseña SMB en el apartado de Credenciales SMB.")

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
            log(f"Probando {PROTO_LABEL[share['protocol']]} ({ver_desc}) → {spec}…")
            opts = mount_options(test_share, v, probe=True, guest_smb=guest_smb)
            r = root.run(["mount", "-t", fstype(share), "-o", opts, spec, str(mp)], timeout=45)
            if r.returncode == 0:
                used_vers = v
                used_path = cand_path
                break
            last_err = (r.stderr or r.stdout).strip()
            short_err = last_err.splitlines()[-1] if last_err else "rechazado"
            log(f"   ↳ No conectó con {ver_desc}: {short_err}")
        if used_vers is not None:
            break

    if used_vers is None:
        raise RuntimeError(friendly_error(last_err, share["protocol"], cfg.get("steam_ip", "")))

    try:
        if not os.access(mp, os.R_OK | os.X_OK):
            raise RuntimeError(
                "Se ha conectado al NAS, pero tu usuario de SteamOS no tiene permisos de lectura en la carpeta.\n\n"
                "En los ajustes NFS de tu NAS:\n"
                "Cambia 'Squash' / 'Mapeo de usuarios' a «Asignar todos los usuarios a admin/root» (all_squash)."
            )
        tree = scan_tree(mp)
    finally:
        root.run(["umount", "-l", str(mp)])
        try:
            mp.rmdir()
        except OSError:
            pass

    log(f"✔ Conectado con {PROTO_LABEL[share['protocol']]} {('v' + used_vers) if used_vers else 'auto'} en {used_path}")
    return {"vers": used_vers, "remote": used_path, "tree": tree}


def plan_links(cfg: dict) -> dict:
    roms = Path(cfg["roms_path"]).expanduser()
    backup_root = roms.parent / "roms_backup_nas"
    plan, owner = {}, {}
    for s in cfg["shares"]:
        src = share_source_dir(s)
        items = []
        if s["mode"] == "systems":
            items = [(roms / sys_, src / sys_, backup_root / sys_, "system", sys_) for sys_ in s["systems"]]
        elif s["mode"] == "folder" and s.get("target"):
            t = Path(s["target"]).expanduser()
            items = [(t, src, t.parent / (t.name + ".backup-nas"), "folder", s["name"])]
        for link, target, backup, kind, label in items:
            if str(link) in plan:
                raise RuntimeError(f"«{link.name}» está asignado en dos carpetas distintas: «{owner[str(link)]}» y «{s['name']}».")
            plan[str(link)] = {
                "link": str(link),
                "target": str(target),
                "backup": str(backup),
                "kind": kind,
                "label": label,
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
            log(f"Restaurada carpeta original: {link}")
        elif rec.get("kind") == "system":
            link.mkdir(parents=True, exist_ok=True)


def _preserve_emudeck_metadata(local_dir: Path, nas_dir: Path):
    """Copies EmuDeck's systeminfo.txt / metadata.txt into the NAS folder if missing there."""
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
                _preserve_emudeck_metadata(link, target)
                b = Path(rec["backup"])
                if b.exists() or b.is_symlink():
                    b = b.with_name(f"{b.name}.{stamp}")
                    rec["backup"] = str(b)
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(link), str(b))
                log(f"Copia de seguridad local: {link.name} → {b}")
            link.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(rec["target"], link)
            records.append(rec)
        except OSError as e:
            errors.append(f"{link.name}: {e}")
    cfg["links"] = records
    log(f"Enlaces simbólicos configurados: {len(records)}")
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
            f"La unidad donde está {path} no permite enlaces simbólicos (¿tarjeta microSD en formato exFAT?).\n"
            "Formatea la microSD en ext4 desde SteamOS o utiliza el almacenamiento interno."
        )


def stop_units(root: Root, units: list):
    autos = [u for u in units if u.endswith(".automount")]
    mounts = [u for u in units if u.endswith(".mount")]
    if autos:
        root.run(["systemctl", "disable", "--now"] + autos)
    if mounts:
        root.run(["systemctl", "stop"] + mounts)


def trigger_and_verify_mount(s: dict, timeout_sec: int = 25) -> bool:
    """Triggers systemd automount by accessing the directory and verifies that it is actually net-mounted."""
    mp = share_mountpoint(s)
    src = share_source_dir(s)
    sh(["ls", "-d", str(src)], timeout=timeout_sec)
    # Give kernel/systemd a moment to finalize mount table entry
    for _ in range(10):
        if is_net_mounted(mp):
            return True
        time.sleep(0.25)
        sh(["ls", str(mp)], timeout=5)
    return is_net_mounted(mp)


def apply_config(log, root: Root, cfg: dict, smb_password: str, force_deps: bool = False):
    shares = cfg["shares"]
    if shares and not valid_host(cfg["nas_ip"]):
        raise RuntimeError("Introduce una IP o hostname de NAS válido.")
    if any(s["mode"] == "systems" for s in shares):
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
            raise RuntimeError("Falta la contraseña SMB en el apartado de Credenciales SMB.")

    log("Configurando unidades de automontaje en systemd…")
    # Limpiar posibles servicios heredados de versiones beta anteriores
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
    root.run_ok(["systemctl", "daemon-reload"])
    for u in new_units:
        if u.endswith(".automount"):
            root.run_ok(["systemctl", "enable", "--now", u])
    cfg["installed_units"] = new_units

    log("Verificando el montaje de las carpetas del NAS…")
    results = []
    for s in shares:
        ok = trigger_and_verify_mount(s, timeout_sec=30)
        results.append((s["name"], ok))
        log(f"  • {s['name']}: {'✔ MONTADA' if ok else '✘ NO RESPONDE'}")

    errors = apply_links(log, cfg)
    save_cfg(cfg)
    return {"results": results, "errors": errors}


def repair(log, root: Root, cfg: dict):
    log("Iniciando reparación completa (paquetes SteamOS, servicios systemd y enlaces)…")
    return apply_config(log, root, cfg, None, force_deps=True)


def uninstall(log, root: Root, cfg: dict, purge_app: bool = False):
    for rec in cfg.get("links", []):
        undo_link(rec, log)
    cfg["links"] = []
    stop_units(root, cfg.get("installed_units", []))
    for s in cfg["shares"]:
        if is_net_mounted(share_mountpoint(s)):
            root.run(["umount", "-l", str(share_mountpoint(s))])
    for u in cfg.get("installed_units", []):
        root.run(["rm", "-f", f"{UNIT_DIR}/{u}"])
    root.run(["systemctl", "disable", ENSURE_UNIT])
    root.run(["rm", "-f", f"{UNIT_DIR}/{ENSURE_UNIT}"])
    root.run(["rm", "-rf", SYS_DIR])
    root.run(["systemctl", "daemon-reload"])
    cfg["installed_units"] = []
    cfg["smb_password_saved"] = False
    save_cfg(cfg)
    for s in cfg["shares"]:
        try:
            share_mountpoint(s).rmdir()
        except OSError:
            pass
    if purge_app:
        log("Eliminando accesos directos y datos de la aplicación…")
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
    log("Desinstalación completada. Tus carpetas locales originales han sido restauradas.")
    return purge_app


def get_status(log, cfg: dict):
    st = {
        "nfs": nfs_installed(),
        "cifs": cifs_installed(),
        "protocols": protocols_in(cfg),
        "nas": None,
        "ensure": unit_enabled(ENSURE_UNIT),
        "shares": {},
        "links_ok": 0,
        "links_total": len(cfg.get("links", [])),
    }
    host = cfg.get("nas_ip", "").strip()
    if valid_host(host):
        st["nas"] = port_open(host, 2049, 1.2) or port_open(host, 445, 1.2)
    installed = set(cfg.get("installed_units", []))
    for s in cfg["shares"]:
        mp = share_mountpoint(s)
        try:
            au = unit_name(mp, "automount")
        except RuntimeError:
            au = ""
        applied = au in installed
        mounted = False
        if applied and st["nas"]:
            mounted = trigger_and_verify_mount(s, timeout_sec=12)
        st["shares"][s["id"]] = {"applied": applied, "enabled": bool(au) and unit_enabled(au), "mounted": mounted}
    st["links_ok"] = sum(1 for r in cfg.get("links", []) if Path(r["link"]).is_symlink() and Path(r["link"]).exists())
    return st


# =============================================================================
# Interactive NAS Guides (Multi-brand)
# =============================================================================
def build_nas_guide_html(brand: str, lip: str) -> str:
    ip_display = lip or "192.168.1.X"
    parts = ip_display.split(".")
    subnet = f"{parts[0]}.{parts[1]}.{parts[2]}.0/24" if len(parts) == 4 and valid_ip(ip_display) else "192.168.1.0/24"

    guides = {
        "ugreen": (
            "UGREEN NAS (UGOS Pro)",
            "/volume1/Emulation",
            [
                "Abre <b>Panel de control → Servicios de archivos → NFS</b> y activa el servicio NFS.",
                "Ve a <b>Carpetas compartidas</b>, edita tu carpeta de ROMs (ej. <code>Emulation</code>) y entra en la pestaña <b>Permisos NFS → Añadir</b>.",
                f"En <b>Host / IP</b> escribe <code>{ip_display}</code> (o toda tu red local <code>{subnet}</code>).",
                "En <b>Permisos</b> selecciona <b>Lectura y Escritura (Read/Write)</b>.",
                "En <b>Squash (Mapeo)</b> elige <b>Asignar todos los usuarios a admin</b> (all_squash) y guarda.",
            ],
        ),
        "synology": (
            "Synology (DSM 7 / DSM 6)",
            "/volume1/Emulation",
            [
                "Ve a <b>Panel de control → Servicios de archivos → NFS</b> y marca <b>Habilitar servicio NFS</b> (puedes activar soporte NFSv4.1).",
                "Ve a <b>Panel de control → Carpeta compartida</b>, selecciona tu carpeta de ROMs y pulsa <b>Editar → Permisos NFS → Crear</b>.",
                f"En <b>Nombre de host o IP</b> introduce <code>{ip_display}</code> (o <code>{subnet}</code>).",
                "En <b>Privilegio</b> elige <b>Lectura/Escritura</b>.",
                "En <b>Squash</b> selecciona <b>Asignar todos los usuarios a admin</b> y marca <i>Permitir conexiones desde puertos no privilegiados</i>.",
            ],
        ),
        "qnap": (
            "QNAP (QTS / QuTS hero)",
            "/Emulation  o  /share/Emulation",
            [
                "Abre <b>Panel de control → Servicios de red y archivos → Win/Mac/NFS/WebDAV → Servicio NFS</b> y actívalo (NFSv3 y/o NFSv4).",
                "Ve a <b>Panel de control → Privilegio → Carpetas compartidas</b> y pulsa el icono de <b>Editar permisos de carpeta compartida</b> en tu carpeta de ROMs.",
                "Cambia el desplegable superior de tipo de permiso a <b>Acceso al host NFS</b>.",
                f"Marca <b>Derecho de acceso</b>, añade <code>{ip_display}</code> (o <code>{subnet}</code>) con permiso <b>Lectura/Escritura</b>.",
                "En <b>Squash</b> elige <b>Squash todos los usuarios</b> con usuario anónimo <code>admin</code> y pulsa Aplicar.",
            ],
        ),
        "truenas": (
            "TrueNAS (SCALE / CORE)",
            "/mnt/tank/Emulation",
            [
                "Ve a <b>Shares → UNIX (NFS) Shares → Add</b> y selecciona tu dataset de ROMs (ej. <code>/mnt/pool/Emulation</code>).",
                f"En <b>Networks</b> añade <code>{subnet}</code> o en <b>Hosts</b> añade <code>{ip_display}</code>.",
                "Abre <b>Advanced Options</b> y en <b>Mapall User</b> selecciona <code>root</code> (o el propietario de tus archivos) y en <b>Mapall Group</b> selecciona <code>wheel</code> / <code>builtin_administrators</code>.",
                "Guarda y asegúrate de que el servicio <b>NFS</b> está en estado <i>Running</i> y con la casilla <i>Start Automatically</i> activada.",
            ],
        ),
        "unraid": (
            "Unraid",
            "/mnt/user/Emulation",
            [
                "Ve a <b>Settings → NFS</b> y pon <b>Enable NFS: Yes</b>.",
                "Ve a la pestaña <b>Shares</b>, entra en tu share de ROMs (ej. <code>Emulation</code>) y baja hasta <b>NFS Security Settings</b>.",
                "Si eliges <b>Security: Public</b>, ya está listo para montar.",
                f"Si eliges <b>Security: Private</b>, en <b>Rule</b> escribe: <code>{ip_display}(sec=sys,rw,insecure,anongid=100,anonuid=99,all_squash)</code>.",
            ],
        ),
        "omv": (
            "OpenMediaVault (OMV)",
            "/export/Emulation",
            [
                "Ve a <b>Servicios → NFS → Configuración</b> y marca <b>Habilitado</b>.",
                "En <b>Servicios → NFS → Recursos compartidos → Crear</b>, elige tu carpeta compartida.",
                f"En <b>Cliente</b> escribe <code>{ip_display}</code> o <code>{subnet}</code> con privilegio <b>Lectura/Escritura</b>.",
                "En <b>Opciones extra</b> deja: <code>subtree_check,insecure,all_squash,anonuid=1000,anongid=100</code> y aplica los cambios.",
            ],
        ),
        "smb": (
            "Cualquier NAS o PC por SMB / Samba (Windows, macOS, CasaOS, etc.)",
            "Emulation",
            [
                "Comparte la carpeta por red (SMB/CIFS) en tu NAS o PC con permisos de lectura y escritura para tu usuario.",
                "En la pestaña <b>1 · Configuración y Carpetas</b> de esta app, rellena tu <b>Usuario SMB</b> y <b>Contraseña SMB</b>.",
                "Al añadir la carpeta en EmuNAS, selecciona el protocolo <b>SMB / CIFS</b> y escribe el nombre del recurso compartido (ej. <code>Emulation</code>).",
            ],
        ),
    }

    title, example_path, steps = guides.get(brand, guides["ugreen"])
    steps_html = "".join(f"<li style='margin-bottom:8px;'>{s}</li>" for s in steps)
    return f"""
    <div style='line-height:1.55; color:#e2e8f0;'>
        <h3 style='color:#38bdf8; margin-top:0;'>{title}</h3>
        <p style='color:#94a3b8;'>
            IP detectada de tu dispositivo: <b style='color:#22c55e;'>{ip_display}</b> &nbsp;|&nbsp;
            Subred local: <b style='color:#38bdf8;'>{subnet}</b> &nbsp;|&nbsp;
            Ruta típica: <code>{example_path}</code>
        </p>
        <ol style='padding-left:20px;'>{steps_html}</ol>
        <p style='color:#94a3b8; font-size:12px; margin-top:14px;'>
            💡 <b>Consejo sobre routers (Eero, Asus, UniFi, etc.):</b> Es recomendable fijar una reserva DHCP (IP fija)
            para tu NAS y para tu consola en la app de tu router. <b>Nunca abras ni reenvíes puertos (Port Forwarding)</b>
            hacia Internet: todo funciona de forma privada dentro de tu red local.
        </p>
    </div>
    """


# =============================================================================
# Qt GUI Classes (Loaded when running in GUI mode)
# =============================================================================
if QtWidgets is not None:

    class Task(QtCore.QThread):
        message = Signal(str)
        ok = Signal(object)
        fail = Signal(str)

        def __init__(self, fn, args):
            super().__init__()
            self.fn, self.args = fn, args

        def run(self):
            try:
                self.ok.emit(self.fn(self.message.emit, *self.args))
            except Exception as e:  # noqa: BLE001
                write_log(traceback.format_exc())
                self.fail.emit(str(e))

    def make_card() -> QtWidgets.QFrame:
        f = QtWidgets.QFrame()
        f.setObjectName("Card")
        return f

    class NasPickerDialog(QtWidgets.QDialog):
        """Modern visual dialog to choose a discovered NAS on the LAN."""

        def __init__(self, parent, found: list):
            super().__init__(parent)
            self.setWindowTitle("Servidores NAS encontrados en tu red")
            self.resize(520, 340)
            self.selected_ip = ""

            lay = QtWidgets.QVBoxLayout(self)
            lbl = QtWidgets.QLabel("Haz doble clic o selecciona tu servidor NAS de la lista:")
            lbl.setObjectName("CardSub")
            lay.addWidget(lbl)

            self.listw = QtWidgets.QListWidget()
            for f in found:
                protos = " · ".join(p for p, ok in (("NFS", f["nfs"]), ("SMB", f["smb"])) if ok)
                host = f" ({f['host']})" if f.get("host") else ""
                item = QtWidgets.QListWidgetItem(f"🖥   {f['ip']}{host}     [{protos}]")
                item.setData(Qt.ItemDataRole.UserRole, f["ip"])
                self.listw.addItem(item)
            if self.listw.count():
                self.listw.setCurrentRow(0)
            self.listw.itemDoubleClicked.connect(self.accept)
            lay.addWidget(self.listw, 1)

            bb = QtWidgets.QDialogButtonBox(
                QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
            )
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)

        def accept(self):
            it = self.listw.currentItem()
            if it:
                self.selected_ip = it.data(Qt.ItemDataRole.UserRole)
            super().accept()

    class ShareDialog(QtWidgets.QDialog):
        def __init__(self, main, share=None):
            super().__init__(main)
            self.main = main
            self.tr_map = STRINGS[main.cfg.get("lang", "es")]
            self.is_new = share is None
            self.share = copy.deepcopy(share) if share else new_share(proto="nfs")
            self.tree = {}
            self.setWindowTitle(
                self.tr_map["dlg_new_title"] if self.is_new else self.tr_map["dlg_edit_title"].format(name=self.share["name"])
            )
            self.resize(680, 720)

            lay = QtWidgets.QVBoxLayout(self)
            lay.setSpacing(12)

            # Top card: Share connection details
            conn_card = make_card()
            form = QtWidgets.QFormLayout(conn_card)
            form.setContentsMargins(16, 16, 16, 16)
            form.setVerticalSpacing(10)

            self.name = QtWidgets.QLineEdit(self.share["name"])
            form.addRow(self.tr_map["dlg_lbl_name"], self.name)

            self.proto = QtWidgets.QComboBox()
            self.proto.addItem(self.tr_map["dlg_proto_nfs"], "nfs")
            self.proto.addItem(self.tr_map["dlg_proto_smb"], "smb")
            self.proto.setCurrentIndex(0 if self.share["protocol"] == "nfs" else 1)
            form.addRow(self.tr_map["dlg_lbl_proto"], self.proto)

            row = QtWidgets.QHBoxLayout()
            self.remote = QtWidgets.QComboBox()
            self.remote.setEditable(True)
            self.remote.setCurrentText(self.share["remote"])
            self.remote.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
            b_list = QtWidgets.QPushButton(self.tr_map["dlg_btn_list"])
            b_list.clicked.connect(self.list_remote)
            row.addWidget(self.remote, 1)
            row.addWidget(b_list)
            form.addRow(self.tr_map["dlg_lbl_remote"], row)

            self.remote_hint = QtWidgets.QLabel()
            self.remote_hint.setObjectName("CardSub")
            self.remote_hint.setWordWrap(True)
            form.addRow("", self.remote_hint)

            exp_row = QtWidgets.QHBoxLayout()
            self.b_explore = QtWidgets.QPushButton(self.tr_map["dlg_btn_explore"])
            self.b_explore.setObjectName("AccentBtn")
            self.b_explore.clicked.connect(self.explore)
            self.conn_badge = QtWidgets.QLabel("")
            self.conn_badge.setStyleSheet("color:#22c55e; font-weight:600;")
            exp_row.addWidget(self.b_explore)
            exp_row.addWidget(self.conn_badge, 1)
            form.addRow("", exp_row)

            self.subdir = QtWidgets.QComboBox()
            self.subdir.setEditable(True)
            self.subdir.setCurrentText(self.share.get("subdir") or ".")
            self.subdir.currentTextChanged.connect(lambda _: self.fill_systems())
            form.addRow(self.tr_map["dlg_lbl_subdir"], self.subdir)
            lay.addWidget(conn_card)

            # Integration Mode Card
            box = QtWidgets.QGroupBox(self.tr_map["dlg_mode_group"])
            bl = QtWidgets.QVBoxLayout(box)
            self.m_systems = QtWidgets.QRadioButton(self.tr_map["dlg_mode_sys"])
            self.m_folder = QtWidgets.QRadioButton(self.tr_map["dlg_mode_fld"])
            self.m_mount = QtWidgets.QRadioButton(self.tr_map["dlg_mode_mnt"])
            for w in (self.m_systems, self.m_folder, self.m_mount):
                bl.addWidget(w)
                w.toggled.connect(self.update_mode)
            trow = QtWidgets.QHBoxLayout()
            self.target = QtWidgets.QLineEdit(self.share.get("target", ""))
            self.target.setPlaceholderText(str(HOME / "Emulation" / "bios"))
            b_t = QtWidgets.QPushButton("…")
            b_t.setFixedWidth(38)
            b_t.clicked.connect(self.pick_target)
            trow.addWidget(self.target)
            trow.addWidget(b_t)
            bl.addLayout(trow)
            lay.addWidget(box)

            # Systems selection Card with live search filter
            self.sys_box = QtWidgets.QGroupBox(self.tr_map["dlg_sys_group"])
            sl = QtWidgets.QVBoxLayout(self.sys_box)

            filter_row = QtWidgets.QHBoxLayout()
            self.filter_edit = QtWidgets.QLineEdit()
            self.filter_edit.setPlaceholderText(self.tr_map["dlg_filter_ph"])
            self.filter_edit.textChanged.connect(self.apply_filter)
            filter_row.addWidget(self.filter_edit, 1)

            b_emu = QtWidgets.QPushButton(self.tr_map["dlg_btn_emudeck"])
            b_emu.clicked.connect(self.check_only_emudeck)
            b_all = QtWidgets.QPushButton(self.tr_map["dlg_btn_all"])
            b_all.clicked.connect(lambda: self.check_all(True))
            b_none = QtWidgets.QPushButton(self.tr_map["dlg_btn_none"])
            b_none.clicked.connect(lambda: self.check_all(False))
            filter_row.addWidget(b_emu)
            filter_row.addWidget(b_all)
            filter_row.addWidget(b_none)
            sl.addLayout(filter_row)

            self.sys_list = QtWidgets.QListWidget()
            self.sys_list.setAlternatingRowColors(True)
            sl.addWidget(self.sys_list, 1)

            self.sys_info = QtWidgets.QLabel(self.tr_map["dlg_sys_hint"])
            self.sys_info.setObjectName("CardSub")
            sl.addWidget(self.sys_info)
            lay.addWidget(self.sys_box, 1)

            # Dialog buttons
            btn_row = QtWidgets.QHBoxLayout()
            btn_row.addStretch()
            b_cancel = QtWidgets.QPushButton(self.tr_map["dlg_cancel"])
            b_cancel.clicked.connect(self.reject)
            b_ok = QtWidgets.QPushButton(self.tr_map["dlg_accept"])
            b_ok.setObjectName("PrimaryBtn")
            b_ok.clicked.connect(self.on_accept)
            btn_row.addWidget(b_cancel)
            btn_row.addWidget(b_ok)
            lay.addLayout(btn_row)

            {"systems": self.m_systems, "folder": self.m_folder, "mount": self.m_mount}[self.share["mode"]].setChecked(True)
            self.proto.currentIndexChanged.connect(self.update_hint)
            self.update_hint()
            self.update_mode()
            self.fill_systems()

        def current_proto(self):
            return self.proto.currentData()

        def update_hint(self):
            if self.current_proto() == "nfs":
                self.remote_hint.setText(
                    "Ejemplos NFS:  /volume1/Emulation (Synology / UGREEN)  ·  /Emulation (QNAP)  ·  "
                    "/mnt/pool/Emulation (TrueNAS)  ·  /export/Emulation (OMV)"
                )
            else:
                self.remote_hint.setText(
                    "Ejemplo SMB:  Emulation  (nombre de la carpeta compartida en tu NAS o PC)."
                )

        def update_mode(self):
            self.target.setEnabled(self.m_folder.isChecked())
            self.sys_box.setEnabled(self.m_systems.isChecked())

        def pick_target(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Ruta local donde enlazar", str(HOME))
            if d:
                self.target.setText(d)

        def check_all(self, val: bool):
            for i in range(self.sys_list.count()):
                it = self.sys_list.item(i)
                if not it.isHidden():
                    it.setCheckState(Qt.CheckState.Checked if val else Qt.CheckState.Unchecked)

        def check_only_emudeck(self):
            roms = Path(self.main.roms_edit.text().strip() or detect_roms_path())
            for i in range(self.sys_list.count()):
                it = self.sys_list.item(i)
                n = it.data(Qt.ItemDataRole.UserRole)
                is_emu = (roms / n).exists() or (roms / n).is_symlink() or n.lower() in KNOWN_SYSTEMS
                it.setCheckState(Qt.CheckState.Checked if is_emu else Qt.CheckState.Unchecked)

        def apply_filter(self, text: str):
            q = text.strip().lower()
            for i in range(self.sys_list.count()):
                it = self.sys_list.item(i)
                it.setHidden(bool(q) and q not in it.text().lower())

        def form_share(self):
            s = copy.deepcopy(self.share)
            s["name"] = self.name.text().strip() or "NAS"
            s["protocol"] = self.current_proto()
            s["remote"] = self.remote.currentText().strip()
            return s

        def fill_systems(self):
            sub = self.subdir.currentText().strip().strip("/") or "."
            names = self.tree.get(sub, []) if self.tree else list(self.share.get("systems", []))
            roms = Path(self.main.roms_edit.text().strip() or detect_roms_path())
            prev = set(self.share.get("systems", []))
            self.sys_list.clear()
            for n in names:
                in_emudeck = (roms / n).exists() or (roms / n).is_symlink()
                friendly = SYSTEM_NAMES.get(n.lower(), "")
                label = f"{n}   —   {friendly}" if friendly else n
                if not in_emudeck and not friendly:
                    label += "   (carpeta personalizada)"
                it = QtWidgets.QListWidgetItem(label)
                it.setData(Qt.ItemDataRole.UserRole, n)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                checked = (n in prev) if prev else (in_emudeck or n.lower() in KNOWN_SYSTEMS)
                it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self.sys_list.addItem(it)
            if self.tree:
                self.sys_info.setText(f"{len(names)} carpetas encontradas en «{sub}».")
            self.apply_filter(self.filter_edit.text())

        def list_remote(self):
            self.main.collect_form()
            cfg = self.main.cfg
            if not valid_host(cfg["nas_ip"]):
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Primero introduce la IP o hostname de tu NAS en la ventana principal.")
                return
            if self.current_proto() == "nfs":
                if not self.main.ensure_root(self):
                    return
                self.main.run_task(
                    "Consultando carpetas NFS del NAS…",
                    list_nfs_exports,
                    (self.main.root, cfg["nas_ip"]),
                    self.on_list,
                    parent=self,
                )
            else:
                self.main.run_task(
                    "Consultando carpetas SMB del NAS…",
                    list_smb_shares,
                    (cfg["nas_ip"], cfg["smb_user"], self.main.smb_pass.text()),
                    self.on_list,
                    parent=self,
                )

        def on_list(self, items):
            cur = self.remote.currentText()
            self.remote.clear()
            self.remote.addItems(items)
            self.remote.setCurrentText(cur if cur in items else (items[0] if items else cur))
            self.remote.showPopup()

        def explore(self):
            self.main.collect_form()
            s = self.form_share()
            if not valid_host(self.main.cfg["nas_ip"]):
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Primero introduce la IP o hostname del NAS.")
                return
            if not s["remote"]:
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Indica la carpeta del NAS o pulsa «Listar carpetas del NAS».")
                return
            if not self.main.ensure_root(self):
                return
            self.main.run_task(
                "Conectando con el NAS y explorando estructura…",
                probe_share,
                (self.main.root, self.main.cfg, s, self.main.smb_pass.text()),
                self.on_probe,
                parent=self,
            )

        def on_probe(self, res):
            self.tree = res["tree"]
            self.share["vers"] = res["vers"]
            if res.get("remote"):
                self.share["remote"] = res["remote"]
                self.remote.setCurrentText(res["remote"])
            ver_txt = f"v{res['vers']}" if res.get("vers") else "auto"
            self.conn_badge.setText(f"✔ Conectado ({PROTO_LABEL[self.current_proto()]} {ver_txt})")
            keys = list(self.tree.keys())
            guess = "."
            if not any(n.lower() in KNOWN_SYSTEMS for n in self.tree.get(".", [])):
                best = max(keys, key=lambda k: sum(n.lower() in KNOWN_SYSTEMS for n in self.tree[k]))
                if sum(n.lower() in KNOWN_SYSTEMS for n in self.tree[best]) > 0:
                    guess = best
            prev = self.share.get("subdir") or ""
            self.subdir.blockSignals(True)
            self.subdir.clear()
            self.subdir.addItems(keys)
            self.subdir.setCurrentText(prev if prev in keys else guess)
            self.subdir.blockSignals(False)
            self.fill_systems()

        def on_accept(self):
            s = self.form_share()
            if not s["remote"]:
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Falta indicar la carpeta en el NAS.")
                return
            s["subdir"] = "" if self.subdir.currentText().strip() in ("", ".") else self.subdir.currentText().strip().strip("/")
            s["mode"] = "systems" if self.m_systems.isChecked() else "folder" if self.m_folder.isChecked() else "mount"
            s["target"] = self.target.text().strip()
            s["systems"] = [
                self.sys_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.sys_list.count())
                if self.sys_list.item(i).checkState() == Qt.CheckState.Checked
            ]
            if s["mode"] == "systems" and not s["systems"]:
                QtWidgets.QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "Marca al menos una consola (pulsa «Conectar al NAS y explorar contenido» si la lista está vacía).",
                )
                return
            if s["mode"] == "folder" and not s["target"]:
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Indica la ruta local donde quieres enlazar la carpeta.")
                return
            if self.is_new:
                base, ids, i = sanitize_id(s["name"]), {x["id"] for x in self.main.cfg["shares"]}, 2
                s["id"] = base
                while s["id"] in ids:
                    s["id"] = f"{base}_{i}"
                    i += 1
            self.result_share = s
            self.accept()

    class MainWindow(QtWidgets.QMainWindow):
        def __init__(self):
            super().__init__()
            self.cfg = load_cfg()
            self.root = Root()
            self.tasks = []
            self.status = None
            self.first_run_checked = False
            self.setWindowTitle(f"{APP_TITLE} v{VERSION} — NAS Mounter for EmuDeck & SteamOS")
            self.resize(1040, 720)
            self.build_ui()
            self.load_form()
            self.retranslate_ui()
            QtCore.QTimer.singleShot(250, self.refresh_status)

        def t(self, key: str) -> str:
            lang = self.cfg.get("lang", "es")
            return STRINGS.get(lang, STRINGS["es"]).get(key, key)

        # ------------------------------------------------------------------ UI Construction
        def build_ui(self):
            central = QtWidgets.QWidget()
            self.setCentralWidget(central)
            root_lay = QtWidgets.QVBoxLayout(central)
            root_lay.setContentsMargins(16, 14, 16, 14)
            root_lay.setSpacing(10)

            # 1. Header Bar
            header = QtWidgets.QFrame()
            header.setObjectName("HeaderBar")
            h_lay = QtWidgets.QHBoxLayout(header)
            h_lay.setContentsMargins(16, 10, 16, 10)

            title_col = QtWidgets.QVBoxLayout()
            title_col.setSpacing(2)
            self.lbl_title = QtWidgets.QLabel(f"<span style='font-size:20px; font-weight:800; color:#38bdf8;'>⚡ {APP_TITLE}</span> "
                                              f"<span style='font-size:12px; color:#64748b;'>v{VERSION}</span>")
            self.lbl_subtitle = QtWidgets.QLabel()
            self.lbl_subtitle.setObjectName("CardSub")
            title_col.addWidget(self.lbl_title)
            title_col.addWidget(self.lbl_subtitle)
            h_lay.addLayout(title_col, 1)

            self.b_lang = QtWidgets.QPushButton("🌐 ES / EN")
            self.b_lang.setToolTip("Cambiar idioma / Switch language")
            self.b_lang.clicked.connect(self.toggle_language)
            h_lay.addWidget(self.b_lang)

            self.b_guide_quick = QtWidgets.QPushButton("❓ Guía NAS")
            self.b_guide_quick.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
            h_lay.addWidget(self.b_guide_quick)

            self.b_ref = QtWidgets.QPushButton()
            self.b_ref.clicked.connect(self.refresh_status)
            h_lay.addWidget(self.b_ref)
            root_lay.addWidget(header)

            # 2. Status Pills Bar
            sbox = QtWidgets.QFrame()
            sbox.setObjectName("StatusBarCard")
            sl = QtWidgets.QHBoxLayout(sbox)
            sl.setContentsMargins(12, 8, 12, 8)
            sl.setSpacing(8)
            self.ind = {}
            for k in ("nfs", "smb", "nas", "boot", "mounts", "links"):
                lbl = QtWidgets.QLabel("…")
                lbl.setObjectName("StatusPill")
                self.ind[k] = lbl
                sl.addWidget(lbl)
            sl.addStretch()
            root_lay.addWidget(sbox)

            # Contextual Warning Banner
            self.banner = QtWidgets.QLabel()
            self.banner.setWordWrap(True)
            self.banner.setStyleSheet(
                "background-color:#3b2110; color:#fde68a; border:1px solid #d97706; padding:10px 14px; border-radius:8px; font-weight:600;"
            )
            self.banner.hide()
            root_lay.addWidget(self.banner)

            # 3. Main Tabs
            self.tabs = QtWidgets.QTabWidget()
            root_lay.addWidget(self.tabs, 1)

            self.tabs.addTab(self.build_main_tab(), "")
            self.tabs.addTab(self.build_links_tab(), "")
            self.tabs.addTab(self.build_guide_tab(), "")
            self.tabs.addTab(self.build_log_tab(), "")

            # 4. Bottom Action Bar
            bar = QtWidgets.QHBoxLayout()
            bar.setSpacing(10)
            self.b_apply = QtWidgets.QPushButton()
            self.b_apply.setObjectName("PrimaryBtn")
            self.b_apply.setMinimumHeight(44)
            self.b_apply.clicked.connect(self.on_apply)

            self.b_repair = QtWidgets.QPushButton()
            self.b_repair.setMinimumHeight(44)
            self.b_repair.clicked.connect(self.on_repair)

            self.b_uninstall = QtWidgets.QPushButton()
            self.b_uninstall.setObjectName("DangerBtn")
            self.b_uninstall.setMinimumHeight(44)
            self.b_uninstall.clicked.connect(self.on_uninstall)

            bar.addWidget(self.b_apply, 3)
            bar.addWidget(self.b_repair, 2)
            bar.addWidget(self.b_uninstall, 1)
            root_lay.addLayout(bar)

        def build_main_tab(self):
            page = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(page)
            lay.setContentsMargins(14, 14, 14, 14)
            lay.setSpacing(14)

            # Left column: Connection & Credentials
            left_col = QtWidgets.QVBoxLayout()
            left_col.setSpacing(12)

            conn_card = make_card()
            c_lay = QtWidgets.QVBoxLayout(conn_card)
            c_lay.setContentsMargins(16, 16, 16, 16)
            c_lay.setSpacing(10)

            self.lbl_card_conn = QtWidgets.QLabel()
            self.lbl_card_conn.setObjectName("CardTitle")
            self.lbl_card_conn_sub = QtWidgets.QLabel()
            self.lbl_card_conn_sub.setObjectName("CardSub")
            self.lbl_card_conn_sub.setWordWrap(True)
            c_lay.addWidget(self.lbl_card_conn)
            c_lay.addWidget(self.lbl_card_conn_sub)

            form = QtWidgets.QFormLayout()
            form.setVerticalSpacing(10)

            r_nas = QtWidgets.QHBoxLayout()
            self.nas_edit = QtWidgets.QLineEdit()
            self.b_scan = QtWidgets.QPushButton()
            self.b_scan.setObjectName("AccentBtn")
            self.b_scan.clicked.connect(self.on_scan)
            r_nas.addWidget(self.nas_edit, 1)
            r_nas.addWidget(self.b_scan)
            self.lbl_nas_host = QtWidgets.QLabel()
            form.addRow(self.lbl_nas_host, r_nas)

            r_ip = QtWidgets.QHBoxLayout()
            self.steam_edit = QtWidgets.QLineEdit()
            self.steam_edit.textChanged.connect(self.update_steam_hint)
            self.b_copy_ip = QtWidgets.QPushButton()
            self.b_copy_ip.clicked.connect(lambda: QtGui.QGuiApplication.clipboard().setText(self.steam_edit.text().strip()))
            r_ip.addWidget(self.steam_edit, 1)
            r_ip.addWidget(self.b_copy_ip)
            self.lbl_local_ip = QtWidgets.QLabel()
            form.addRow(self.lbl_local_ip, r_ip)

            self.steam_hint = QtWidgets.QLabel()
            self.steam_hint.setObjectName("CardSub")
            self.steam_hint.setWordWrap(True)
            form.addRow("", self.steam_hint)

            r_roms = QtWidgets.QHBoxLayout()
            self.roms_edit = QtWidgets.QLineEdit()
            b_br = QtWidgets.QPushButton("…")
            b_br.setFixedWidth(36)
            b_br.clicked.connect(self.pick_roms)
            self.b_det_roms = QtWidgets.QPushButton()
            self.b_det_roms.clicked.connect(lambda: self.roms_edit.setText(detect_roms_path()))
            self.b_open_roms = QtWidgets.QPushButton()
            self.b_open_roms.clicked.connect(lambda: open_in_file_manager(Path(self.roms_edit.text().strip())))
            r_roms.addWidget(self.roms_edit, 1)
            r_roms.addWidget(b_br)
            r_roms.addWidget(self.b_det_roms)
            r_roms.addWidget(self.b_open_roms)
            self.lbl_roms_path = QtWidgets.QLabel()
            form.addRow(self.lbl_roms_path, r_roms)

            c_lay.addLayout(form)
            left_col.addWidget(conn_card)

            # SMB Credentials Card
            smb_card = make_card()
            s_lay = QtWidgets.QVBoxLayout(smb_card)
            s_lay.setContentsMargins(16, 14, 16, 14)
            s_lay.setSpacing(8)
            self.lbl_card_smb = QtWidgets.QLabel()
            self.lbl_card_smb.setObjectName("CardTitle")
            s_lay.addWidget(self.lbl_card_smb)

            s_form = QtWidgets.QFormLayout()
            s_form.setVerticalSpacing(8)
            self.smb_user = QtWidgets.QLineEdit()
            self.lbl_smb_user = QtWidgets.QLabel()
            s_form.addRow(self.lbl_smb_user, self.smb_user)

            r_pass = QtWidgets.QHBoxLayout()
            self.smb_pass = QtWidgets.QLineEdit()
            self.smb_pass.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
            self.b_eye = QtWidgets.QPushButton("👁")
            self.b_eye.setFixedWidth(38)
            self.b_eye.setCheckable(True)
            self.b_eye.toggled.connect(
                lambda checked: self.smb_pass.setEchoMode(
                    QtWidgets.QLineEdit.EchoMode.Normal if checked else QtWidgets.QLineEdit.EchoMode.Password
                )
            )
            r_pass.addWidget(self.smb_pass, 1)
            r_pass.addWidget(self.b_eye)
            self.lbl_smb_pass = QtWidgets.QLabel()
            s_form.addRow(self.lbl_smb_pass, r_pass)
            s_lay.addLayout(s_form)

            self.lbl_smb_note = QtWidgets.QLabel()
            self.lbl_smb_note.setObjectName("CardSub")
            self.lbl_smb_note.setWordWrap(True)
            s_lay.addWidget(self.lbl_smb_note)
            left_col.addWidget(smb_card)
            left_col.addStretch()

            lay.addLayout(left_col, 5)

            # Right column: NAS Shares List
            shares_card = make_card()
            sh_lay = QtWidgets.QVBoxLayout(shares_card)
            sh_lay.setContentsMargins(16, 16, 16, 16)
            sh_lay.setSpacing(10)

            self.lbl_card_shares = QtWidgets.QLabel()
            self.lbl_card_shares.setObjectName("CardTitle")
            self.lbl_card_shares_sub = QtWidgets.QLabel()
            self.lbl_card_shares_sub.setObjectName("CardSub")
            self.lbl_card_shares_sub.setWordWrap(True)
            sh_lay.addWidget(self.lbl_card_shares)
            sh_lay.addWidget(self.lbl_card_shares_sub)

            self.table = QtWidgets.QTableWidget(0, 5)
            self.table.setAlternatingRowColors(True)
            hh = self.table.horizontalHeader()
            hh.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.verticalHeader().setVisible(False)
            self.table.doubleClicked.connect(self.on_edit_share)
            sh_lay.addWidget(self.table, 1)

            self.lbl_empty_shares = QtWidgets.QLabel()
            self.lbl_empty_shares.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.lbl_empty_shares.setStyleSheet("color:#64748b; padding:18px; font-style:italic;")
            sh_lay.addWidget(self.lbl_empty_shares)

            btn_row = QtWidgets.QHBoxLayout()
            self.b_add_sh = QtWidgets.QPushButton()
            self.b_add_sh.setObjectName("AccentBtn")
            self.b_add_sh.clicked.connect(self.on_add_share)
            self.b_edit_sh = QtWidgets.QPushButton()
            self.b_edit_sh.clicked.connect(self.on_edit_share)
            self.b_open_sh = QtWidgets.QPushButton()
            self.b_open_sh.clicked.connect(self.on_open_share)
            self.b_del_sh = QtWidgets.QPushButton()
            self.b_del_sh.setObjectName("DangerBtn")
            self.b_del_sh.clicked.connect(self.on_remove_share)

            btn_row.addWidget(self.b_add_sh)
            btn_row.addWidget(self.b_edit_sh)
            btn_row.addWidget(self.b_open_sh)
            btn_row.addWidget(self.b_del_sh)
            btn_row.addStretch()
            sh_lay.addLayout(btn_row)

            lay.addWidget(shares_card, 6)
            return page

        def build_links_tab(self):
            page = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(page)
            lay.setContentsMargins(16, 16, 16, 16)
            lay.setSpacing(10)

            self.lbl_links_header = QtWidgets.QLabel()
            self.lbl_links_header.setObjectName("CardTitle")
            self.lbl_links_sub = QtWidgets.QLabel()
            self.lbl_links_sub.setObjectName("CardSub")
            lay.addWidget(self.lbl_links_header)
            lay.addWidget(self.lbl_links_sub)

            self.links_table = QtWidgets.QTableWidget(0, 4)
            self.links_table.setAlternatingRowColors(True)
            hh = self.links_table.horizontalHeader()
            hh.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
            hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
            self.links_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.links_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.links_table.verticalHeader().setVisible(False)
            self.links_table.doubleClicked.connect(self.on_open_link_row)
            lay.addWidget(self.links_table, 1)
            return page

        def build_guide_tab(self):
            page = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(page)
            lay.setContentsMargins(16, 16, 16, 16)
            lay.setSpacing(12)

            top = QtWidgets.QHBoxLayout()
            lbl = QtWidgets.QLabel("Selecciona la marca o sistema de tu NAS:")
            lbl.setObjectName("CardTitle")
            self.brand_combo = QtWidgets.QComboBox()
            for code, label in (
                ("ugreen", "UGREEN NAS (UGOS Pro)"),
                ("synology", "Synology (DSM 7 / DSM 6)"),
                ("qnap", "QNAP (QTS / QuTS hero)"),
                ("truenas", "TrueNAS (SCALE / CORE)"),
                ("unraid", "Unraid"),
                ("omv", "OpenMediaVault (OMV)"),
                ("smb", "Cualquier NAS / PC mediante SMB / Samba"),
            ):
                self.brand_combo.addItem(label, code)
            self.brand_combo.currentIndexChanged.connect(self.update_guide_view)
            top.addWidget(lbl)
            top.addWidget(self.brand_combo, 1)
            top.addStretch()
            lay.addLayout(top)

            self.guide_browser = QtWidgets.QTextBrowser()
            self.guide_browser.setOpenExternalLinks(True)
            self.guide_browser.setStyleSheet(
                "background-color:#131b26; border:1px solid #1f2b3d; border-radius:10px; padding:16px;"
            )
            lay.addWidget(self.guide_browser, 1)
            return page

        def build_log_tab(self):
            page = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(page)
            lay.setContentsMargins(16, 16, 16, 16)
            lay.setSpacing(10)

            self.log_view = QtWidgets.QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setStyleSheet("font-family: 'JetBrains Mono', 'Fira Code', 'Monospace', monospace; font-size: 12px;")
            lay.addWidget(self.log_view, 1)

            row = QtWidgets.QHBoxLayout()
            self.b_copy_log = QtWidgets.QPushButton()
            self.b_copy_log.clicked.connect(lambda: QtGui.QGuiApplication.clipboard().setText(self.log_view.toPlainText()))
            self.b_clear_log = QtWidgets.QPushButton()
            self.b_clear_log.clicked.connect(self.log_view.clear)
            row.addWidget(self.b_copy_log)
            row.addWidget(self.b_clear_log)
            row.addStretch()
            lay.addLayout(row)
            return page

        # ------------------------------------------------------------------ Language & Labels
        def toggle_language(self):
            self.cfg["lang"] = "en" if self.cfg.get("lang") == "es" else "es"
            save_cfg(self.cfg)
            self.retranslate_ui()
            if self.status:
                self.show_status(self.status)
            else:
                self.fill_table()

        def retranslate_ui(self):
            self.lbl_subtitle.setText(self.t("subtitle"))
            self.b_ref.setText(self.t("btn_refresh"))
            self.tabs.setTabText(0, self.t("tab_main"))
            self.tabs.setTabText(1, self.t("tab_links"))
            self.tabs.setTabText(2, self.t("tab_guide"))
            self.tabs.setTabText(3, self.t("tab_log"))

            self.lbl_card_conn.setText(self.t("card_conn"))
            self.lbl_card_conn_sub.setText(self.t("card_conn_sub"))
            self.lbl_nas_host.setText(self.t("lbl_nas_host"))
            self.nas_edit.setPlaceholderText(self.t("ph_nas_host"))
            self.b_scan.setText(self.t("btn_scan"))
            self.lbl_local_ip.setText(self.t("lbl_local_ip"))
            self.steam_edit.setPlaceholderText(self.t("ph_local_ip"))
            self.b_copy_ip.setText(self.t("btn_copy"))
            self.lbl_roms_path.setText(self.t("lbl_roms_path"))
            self.b_det_roms.setText(self.t("btn_detect"))
            self.b_open_roms.setText(self.t("btn_open"))

            self.lbl_card_smb.setText(self.t("card_smb"))
            self.lbl_smb_user.setText(self.t("lbl_smb_user"))
            self.smb_user.setPlaceholderText(self.t("ph_smb_user"))
            self.lbl_smb_pass.setText(self.t("lbl_smb_pass"))
            self.smb_pass.setPlaceholderText(
                self.t("ph_smb_pass_saved") if self.cfg.get("smb_password_saved") else self.t("ph_smb_pass_empty")
            )
            self.lbl_smb_note.setText(self.t("smb_note"))

            self.lbl_card_shares.setText(self.t("card_shares"))
            self.lbl_card_shares_sub.setText(self.t("card_shares_sub"))
            self.table.setHorizontalHeaderLabels(
                [self.t("col_name"), self.t("col_proto"), self.t("col_remote"), self.t("col_mode"), self.t("col_status")]
            )
            self.lbl_empty_shares.setText(self.t("empty_shares"))
            self.b_add_sh.setText(self.t("btn_add_share"))
            self.b_edit_sh.setText(self.t("btn_edit_share"))
            self.b_open_sh.setText(self.t("btn_open_share"))
            self.b_del_sh.setText(self.t("btn_del_share"))

            self.b_apply.setText(self.t("btn_apply"))
            self.b_repair.setText(self.t("btn_repair"))
            self.b_uninstall.setText(self.t("btn_uninstall"))

            self.lbl_links_header.setText(self.t("links_header"))
            self.lbl_links_sub.setText(self.t("links_sub"))
            self.links_table.setHorizontalHeaderLabels(
                [self.t("col_link_sys"), self.t("col_link_local"), self.t("col_link_target"), self.t("col_link_state")]
            )

            self.b_copy_log.setText(self.t("btn_copy_log"))
            self.b_clear_log.setText(self.t("btn_clear_log"))
            self.update_steam_hint()
            self.update_guide_view()

        # ------------------------------------------------------------------ Form Data & Tables
        def load_form(self):
            c = self.cfg
            self.nas_edit.setText(c["nas_ip"])
            self.steam_edit.setText(c["steam_ip"] or local_ip())
            self.smb_user.setText(c["smb_user"])
            self.roms_edit.setText(c["roms_path"] or detect_roms_path())
            self.fill_table()
            self.fill_links_table()
            self.update_steam_hint()

        def collect_form(self):
            c = self.cfg
            c["nas_ip"] = self.nas_edit.text().strip()
            c["steam_ip"] = self.steam_edit.text().strip()
            c["smb_user"] = self.smb_user.text().strip()
            c["roms_path"] = self.roms_edit.text().strip()

        def update_steam_hint(self):
            typed, real = self.steam_edit.text().strip(), local_ip()
            if typed and real and typed != real:
                self.steam_hint.setText(
                    f"⚠️ <span style='color:#fbbf24;'>La IP actual de este dispositivo es <b>{real}</b> (distinta de {typed}).</span>"
                )
            else:
                ip_show = typed or real or "192.168.1.X"
                subnet = ".".join(ip_show.split(".")[:3]) + ".0/24" if valid_ip(ip_show) else "192.168.1.0/24"
                self.steam_hint.setText(
                    f"Autoriza esta IP (<b>{ip_show}</b>) o tu red local (<b>{subnet}</b>) en los Permisos NFS de tu NAS."
                )
            self.update_guide_view()

        def update_guide_view(self):
            if hasattr(self, "guide_browser"):
                brand = self.brand_combo.currentData() or "ugreen"
                lip = self.steam_edit.text().strip() or local_ip()
                self.guide_browser.setHtml(build_nas_guide_html(brand, lip))

        def pick_roms(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Carpeta ROMs de EmuDeck", self.roms_edit.text() or str(HOME))
            if d:
                self.roms_edit.setText(d)

        def fill_table(self):
            shares = self.cfg["shares"]
            self.table.setRowCount(0)
            self.lbl_empty_shares.setVisible(len(shares) == 0)
            mode_map = {
                "systems": self.t("mode_systems"),
                "folder": self.t("mode_folder"),
                "mount": self.t("mode_mount"),
            }
            for s in shares:
                r = self.table.rowCount()
                self.table.insertRow(r)
                uso = mode_map.get(s["mode"], s["mode"])
                if s["mode"] == "systems":
                    uso += f" ({len(s['systems'])})"
                st_txt = self.t("st_pending")
                st_color = "#94a3b8"
                if self.status and s["id"] in self.status["shares"]:
                    x = self.status["shares"][s["id"]]
                    if x["applied"]:
                        if x["mounted"]:
                            st_txt, st_color = self.t("st_mounted"), "#22c55e"
                        else:
                            st_txt, st_color = self.t("st_unmounted"), "#ef4444"
                remote = s["remote"] + (f"/{s['subdir']}" if s.get("subdir") else "")
                proto_str = PROTO_LABEL[s["protocol"]] + (f" v{s['vers']}" if s.get("vers") else "")
                for col, val in enumerate((s["name"], proto_str, remote, uso, st_txt)):
                    it = QtWidgets.QTableWidgetItem(val)
                    if col == 4:
                        it.setForeground(QtGui.QBrush(QtGui.QColor(st_color)))
                    self.table.setItem(r, col, it)

        def fill_links_table(self):
            links = self.cfg.get("links", [])
            self.links_table.setRowCount(0)
            for rec in links:
                r = self.links_table.rowCount()
                self.links_table.insertRow(r)
                link_p = Path(rec["link"])
                ok = link_p.is_symlink() and link_p.exists()
                label = rec.get("label") or link_p.name
                friendly = SYSTEM_NAMES.get(label.lower(), "")
                sys_txt = f"{label} ({friendly})" if friendly else label
                st_txt = "✔ Activo" if ok else "✘ Sin conexión"
                for col, val in enumerate((sys_txt, rec["link"], rec["target"], st_txt)):
                    it = QtWidgets.QTableWidgetItem(val)
                    if col == 3:
                        it.setForeground(QtGui.QBrush(QtGui.QColor("#22c55e" if ok else "#ef4444")))
                    self.links_table.setItem(r, col, it)

        # ------------------------------------------------------------------ Tasks & Privileges
        def log(self, msg: str):
            self.log_view.appendPlainText(msg)
            write_log(msg)

        def set_busy(self, busy: bool):
            for b in (self.b_apply, self.b_repair, self.b_uninstall):
                b.setEnabled(not busy)

        def run_task(self, title: str, fn, args: tuple, on_ok=None, parent=None):
            parent = parent or self
            dlg = QtWidgets.QProgressDialog(title, None, 0, 0, parent)
            dlg.setWindowTitle(APP_TITLE)
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.setMinimumWidth(480)
            dlg.show()
            self.set_busy(True)
            self.log(f"── {title}")
            t = Task(fn, args)
            self.tasks.append(t)

            def message(m):
                self.log(m)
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
                self.log("ERROR: " + err)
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
                    f"Tu usuario de SteamOS («{USER}») aún no tiene contraseña de administración (sudo), "
                    "necesaria para configurar el montaje automático.\n\n"
                    "¿Quieres crear una ahora? Se abrirá una terminal: escríbela dos veces y recuérdala.",
                )
                if r != QtWidgets.QMessageBox.StandardButton.Yes:
                    return False
                if shutil.which("konsole"):
                    subprocess.run(["konsole", "--nofork", "-e", "bash", "-c", 'passwd; echo; read -rp "Pulsa Intro para cerrar..." _'])
                else:
                    QtWidgets.QMessageBox.information(parent, APP_TITLE, "Abre una terminal, ejecuta «passwd» y vuelve a intentarlo.")
                    return False
            for _ in range(3):
                pw, ok = QtWidgets.QInputDialog.getText(
                    parent,
                    APP_TITLE,
                    f"Introduce la contraseña sudo de «{USER}»:",
                    QtWidgets.QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return False
                if self.root.validate(pw):
                    return True
                QtWidgets.QMessageBox.warning(parent, APP_TITLE, "Contraseña incorrecta.")
            return False

        # ------------------------------------------------------------------ Status Updates
        def _set_pill(self, key: str, ok, label: str, neutral: bool = False):
            if neutral or ok is None:
                c, bg, bd = "#94a3b8", "#161f2e", "#26354d"
            elif ok:
                c, bg, bd = "#34d399", "#0d2821", "#10b981"
            else:
                c, bg, bd = "#fb7185", "#2c1219", "#f43f5e"
            self.ind[key].setStyleSheet(
                f"background-color:{bg}; border:1px solid {bd}; color:{c}; border-radius:12px; padding:4px 11px; font-weight:600;"
            )
            self.ind[key].setText(f"●  {label}")

        def refresh_status(self):
            self.collect_form()
            self.run_status_task()

        def run_status_task(self):
            t = Task(get_status, (copy.deepcopy(self.cfg),))
            self.tasks.append(t)
            for k in self.ind:
                self._set_pill(k, None, "…", neutral=True)
            t.ok.connect(self.show_status)
            t.fail.connect(lambda e: self.log("Estado: " + e))
            t.finished.connect(lambda: t in self.tasks and self.tasks.remove(t))
            t.start()

        def show_status(self, st: dict):
            self.status = st
            protos = st["protocols"]
            self._set_pill("nfs", st["nfs"], self.t("status_nfs"), neutral="nfs" not in protos and st["nfs"])
            self._set_pill("smb", st["cifs"], self.t("status_smb"), neutral="smb" not in protos)
            self._set_pill("nas", st["nas"], self.t("status_nas"), neutral=st["nas"] is None)
            sh_ = st["shares"]
            applied = [v for v in sh_.values() if v["applied"]]
            self._set_pill(
                "boot",
                bool(applied) and st["ensure"] and all(v["enabled"] for v in applied),
                self.t("status_boot"),
                neutral=not applied,
            )
            n_m = sum(v["mounted"] for v in applied)
            self._set_pill(
                "mounts",
                bool(applied) and n_m == len(applied),
                f"{self.t('status_mounts')} {n_m}/{len(applied)}",
                neutral=not applied,
            )
            self._set_pill(
                "links",
                st["links_total"] > 0 and st["links_ok"] == st["links_total"],
                f"{self.t('status_links')} {st['links_ok']}/{st['links_total']}",
                neutral=st["links_total"] == 0,
            )
            need_fix = (
                ("nfs" in protos and not st["nfs"])
                or ("smb" in protos and not st["cifs"])
                or (applied and not all(v["enabled"] for v in applied))
                or (st["links_ok"] < st["links_total"] and st["nas"])
            )
            if need_fix:
                self.banner.setText(self.t("banner_fix"))
                self.banner.show()
            elif st["nas"] is False and applied:
                self.banner.setText(self.t("banner_offline"))
                self.banner.show()
            else:
                self.banner.hide()
            self.fill_table()
            self.fill_links_table()
            if not self.first_run_checked:
                self.first_run_checked = True
                if not st["nfs"]:
                    QtCore.QTimer.singleShot(200, self.prompt_first_run_deps)

        def prompt_first_run_deps(self):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Information)
            msg.setText("<b>¡Bienvenido a EmuNAS!</b>")
            msg.setInformativeText(
                "Hemos detectado que tu SteamOS aún no tiene instalado el soporte de red para NAS "
                "(<code>nfs-utils</code> / <code>cifs-utils</code>).\n\n"
                "¿Quieres que EmuNAS instale los componentes necesarios ahora mismo de forma automática?"
            )
            b_install = msg.addButton("✔ Instalar soporte NAS ahora", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            msg.addButton("Más tarde", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()
            if msg.clickedButton() == b_install:
                if self.ensure_root():
                    self.run_task(
                        "Instalando soporte NFS y SMB en SteamOS…",
                        ensure_deps,
                        (self.root, {"nfs", "smb"}, True),
                        lambda _: self.run_status_task(),
                    )

        # ------------------------------------------------------------------ Actions
        def on_scan(self):
            self.collect_form()
            self.run_task("Buscando servidores NAS en la red local…", scan_network, (self.cfg["steam_ip"],), self.on_scan_done)

        def on_scan_done(self, found: list):
            if not found:
                QtWidgets.QMessageBox.information(
                    self,
                    APP_TITLE,
                    "No se ha detectado ningún servidor con NFS (puerto 2049) o SMB (puerto 445) abierto en tu subred.\n\n"
                    "Comprueba que el servicio NFS o SMB esté activado en tu NAS, o escribe su IP manualmente.",
                )
                return
            dlg = NasPickerDialog(self, found)
            if dlg.exec() and dlg.selected_ip:
                self.nas_edit.setText(dlg.selected_ip)

        def on_add_share(self):
            self.collect_form()
            d = ShareDialog(self)
            if d.exec():
                self.cfg["shares"].append(d.result_share)
                self.fill_table()

        def selected_index(self) -> int:
            rows = self.table.selectionModel().selectedRows()
            return rows[0].row() if rows else (-1 if self.table.rowCount() != 1 else 0)

        def on_edit_share(self, *_):
            i = self.selected_index()
            if i < 0:
                return
            self.collect_form()
            d = ShareDialog(self, self.cfg["shares"][i])
            if d.exec():
                self.cfg["shares"][i] = d.result_share
                self.fill_table()

        def on_open_share(self):
            i = self.selected_index()
            if i < 0:
                return
            s = self.cfg["shares"][i]
            p = share_source_dir(s)
            if p.exists():
                open_in_file_manager(p)
            else:
                QtWidgets.QMessageBox.information(self, APP_TITLE, "Aplica primero la configuración para montar esta carpeta.")

        def on_open_link_row(self, idx):
            links = self.cfg.get("links", [])
            if 0 <= idx.row() < len(links):
                open_in_file_manager(Path(links[idx.row()]["link"]))

        def on_remove_share(self):
            i = self.selected_index()
            if i < 0:
                return
            s = self.cfg["shares"][i]
            if (
                QtWidgets.QMessageBox.question(
                    self, APP_TITLE, f"¿Quitar la carpeta «{s['name']}»?\n(Pulsa «Guardar y Aplicar» después para hacer efectivo el cambio)."
                )
                == QtWidgets.QMessageBox.StandardButton.Yes
            ):
                del self.cfg["shares"][i]
                self.fill_table()

        def on_apply(self):
            self.collect_form()
            c = self.cfg
            if c["shares"] and not valid_host(c["nas_ip"]):
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Introduce una dirección IP o hostname de NAS válido.")
                return
            if not c["shares"]:
                if (
                    QtWidgets.QMessageBox.question(
                        self, APP_TITLE, "No hay ninguna carpeta en la lista. Se desmontarán las unidades actuales. ¿Continuar?"
                    )
                    != QtWidgets.QMessageBox.StandardButton.Yes
                ):
                    return
            if not self.ensure_root():
                return
            self.run_task(
                "Aplicando configuración, montajes y enlaces…",
                apply_config,
                (self.root, c, self.smb_pass.text()),
                self.on_applied,
            )

        def on_applied(self, res: dict):
            self.smb_pass.clear()
            self.load_form()
            self.retranslate_ui()
            bad = [n for n, ok in res["results"] if not ok]
            msg = (
                "✔ ¡Configuración aplicada con éxito!\n\n"
                "Tus carpetas del NAS ya están enlazadas en EmuDeck y se montarán automáticamente en cada arranque "
                "(tanto en Modo Juego como en Modo Escritorio)."
            )
            if bad:
                msg += "\n\n⚠️ Carpetas que aún no responden: " + ", ".join(bad)
            if res["errors"]:
                msg += "\n\n⚠️ Incidencias con enlaces:\n" + "\n".join(res["errors"])
            msg += "\n\nSiguiente paso recomendado: abre Steam ROM Manager (en EmuDeck) o ES-DE para ver tus juegos."
            QtWidgets.QMessageBox.information(self, APP_TITLE, msg)
            self.run_status_task()

        def on_repair(self):
            self.collect_form()
            if not self.cfg["shares"]:
                QtWidgets.QMessageBox.information(self, APP_TITLE, "Todavía no hay carpetas configuradas para reparar.")
                return
            if not self.ensure_root():
                return
            self.run_task("Reparando instalación y reactivando montajes…", repair, (self.root, self.cfg), self.on_applied)

        def on_uninstall(self):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            msg.setText("<b>¿Qué deseas desinstalar?</b>")
            msg.setInformativeText(
                "• <b>Solo desmontar y restaurar EmuDeck:</b> elimina los montajes automáticos y enlaces simbólicos, "
                "y devuelve tus carpetas originales de EmuDeck a su sitio (conservando la app EmuNAS).\n\n"
                "• <b>Desinstalación completa:</b> restaura EmuDeck y además borra todos los datos locales, "
                "el entorno de EmuNAS y los accesos directos del sistema.\n\n"
                "(Tus archivos dentro del NAS nunca se tocan)."
            )
            b_mounts = msg.addButton("Solo desmontar y restaurar EmuDeck", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            b_purge = msg.addButton("🗑 Desinstalación completa (Borrar todo)", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            b_cancel = msg.addButton("Cancelar", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()

            clicked = msg.clickedButton()
            if clicked == b_cancel or clicked not in (b_mounts, b_purge):
                return
            purge = clicked == b_purge
            if not self.ensure_root():
                return

            def after_uninstall(purged):
                if purged:
                    QtWidgets.QMessageBox.information(
                        self,
                        APP_TITLE,
                        "EmuNAS se ha desinstalado por completo y las carpetas de EmuDeck han sido restauradas.\n"
                        "La aplicación se cerrará ahora.",
                    )
                    QtWidgets.QApplication.quit()
                else:
                    QtWidgets.QMessageBox.information(
                        self, APP_TITLE, "Montajes eliminados y carpetas originales de EmuDeck restauradas."
                    )
                    self.load_form()
                    self.run_status_task()

            self.run_task(
                "Desinstalando y restaurando carpetas originales…",
                uninstall,
                (self.root, self.cfg, purge),
                after_uninstall,
            )

        def closeEvent(self, e):
            if any(t.isRunning() for t in self.tasks):
                QtWidgets.QMessageBox.warning(self, APP_TITLE, "Espera a que finalice la operación en curso.")
                e.ignore()
                return
            self.collect_form()
            save_cfg(self.cfg)
            e.accept()


# =============================================================================
# CLI & Entry Point
# =============================================================================
def run_cli(args) -> int:
    cfg = load_cfg()
    if args.status:
        st = get_status(print, cfg)
        print(f"=== {APP_TITLE} v{VERSION} ===")
        print(f"NAS Host:       {cfg.get('nas_ip') or '(not set)'}")
        print(f"NAS Online:     {'YES' if st['nas'] else 'NO'}")
        print(f"NFS Client:     {'Installed' if st['nfs'] else 'Missing'}")
        print(f"SMB Client:     {'Installed' if st['cifs'] else 'Missing'}")
        print(f"Boot Service:   {'Enabled' if st['ensure'] else 'Disabled'}")
        print(f"Active Links:   {st['links_ok']}/{st['links_total']}")
        for s in cfg.get("shares", []):
            info = st["shares"].get(s["id"], {})
            state = "MOUNTED" if info.get("mounted") else ("UNMOUNTED" if info.get("applied") else "NOT APPLIED")
            print(f"  - [{s['protocol'].upper()}] {s['name']}: {s['remote']} -> {state}")
        return 0

    root = Root()
    if not root.check_nopasswd():
        pw = getpass.getpass(f"[sudo] password for {USER}: ")
        if not root.validate(pw):
            print("Invalid sudo password.", file=sys.stderr)
            return 1

    if args.repair:
        repair(print, root, cfg)
        return 0
    if args.apply:
        apply_config(print, root, cfg, None)
        return 0
    if args.uninstall:
        uninstall(print, root, cfg)
        return 0
    return 0


def main():
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} — Mount NAS ROMs on SteamOS & EmuDeck")
    parser.add_argument("--status", action="store_true", help="Show current mount and symlink status")
    parser.add_argument("--repair", action="store_true", help="Reinstall packages after SteamOS update and remount")
    parser.add_argument("--apply", action="store_true", help="Apply saved configuration from CLI")
    parser.add_argument("--uninstall", action="store_true", help="Remove mounts and restore original local folders")
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {VERSION}")
    args = parser.parse_args()

    if os.geteuid() == 0:
        print("Please run EmuNAS as your normal user (e.g. deck), not as root.")
        sys.exit(1)

    if args.status or args.repair or args.apply or args.uninstall:
        sys.exit(run_cli(args))

    if QtWidgets is None:
        print("Error: PySide6 or PyQt6 is required for the graphical interface. Run ./install.sh first.", file=sys.stderr)
        sys.exit(1)

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setDesktopFileName(APP_ID)
    app.setStyleSheet(MODERN_QSS)

    for icon_name in ("emunas.svg", "nas-roms.svg"):
        icon = Path(__file__).with_name(icon_name)
        if icon.exists():
            app.setWindowIcon(QtGui.QIcon(str(icon)))
            break

    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
