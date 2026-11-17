#!/usr/bin/env python3
"""
EmuNAS — Sincronizador de ROMs en NAS para EmuDeck y SteamOS
============================================================
Aplicación gráfica minimalista y asistente guiado para montar carpetas
de cualquier NAS (NFS o SMB) en SteamOS y enlazarlas en EmuDeck.

Licencia: MIT
"""
import argparse
import concurrent.futures
import copy
import datetime
import fcntl
import getpass
import ipaddress
import json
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
VERSION = "3.1.0"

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
QFrame#Card {
    background-color: #161d28;
    border: 1px solid #232e3f;
    border-radius: 12px;
}
QFrame#ShareCard {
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
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #0b0f16;
    border: 1px solid #263244;
    border-radius: 8px;
    padding: 8px 12px;
    color: #f0f6fc;
    selection-background-color: #2563eb;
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
# Icon Generator (Programmatic PNG + QIcon, zero SVG plugin dependency)
# =============================================================================
def create_app_icon() -> "QtGui.QIcon":
    icon = QtGui.QIcon()
    for size in (16, 32, 48, 64, 128, 256):
        pix = render_app_pixmap(size)
        icon.addPixmap(pix)
    return icon


def render_app_pixmap(size: int) -> "QtGui.QPixmap":
    pix = QtGui.QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
    s = float(size)

    # Background squircle
    bg_grad = QtGui.QLinearGradient(0, 0, s, s)
    bg_grad.setColorAt(0.0, QtGui.QColor("#1e293b"))
    bg_grad.setColorAt(1.0, QtGui.QColor("#0f172a"))
    p.setPen(QtGui.QPen(QtGui.QColor("#334155"), max(1.0, s * 0.02)))
    p.setBrush(QtGui.QBrush(bg_grad))
    m = s * 0.06
    p.drawRoundedRect(QtCore.QRectF(m, m, s - 2 * m, s - 2 * m), s * 0.22, s * 0.22)

    # Minimalist NAS Drive Bay 1 (Top)
    bay_w = s * 0.58
    bay_h = s * 0.19
    bay_x = (s - bay_w) / 2.0
    bay1_y = s * 0.25
    bay2_y = s * 0.50

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor("#3b82f6"))
    p.drawRoundedRect(QtCore.QRectF(bay_x, bay1_y, bay_w, bay_h), s * 0.05, s * 0.05)

    p.setBrush(QtGui.QColor("#2563eb"))
    p.drawRoundedRect(QtCore.QRectF(bay_x, bay2_y, bay_w, bay_h), s * 0.05, s * 0.05)

    # LED dots on bays
    p.setBrush(QtGui.QColor("#ffffff"))
    dot_r = s * 0.032
    p.drawEllipse(QtCore.QPointF(bay_x + bay_w - s * 0.09, bay1_y + bay_h / 2.0), dot_r, dot_r)
    p.setBrush(QtGui.QColor("#34d399"))
    p.drawEllipse(QtCore.QPointF(bay_x + bay_w - s * 0.09, bay2_y + bay_h / 2.0), dot_r, dot_r)

    # Subtle accent bar at bottom
    p.setBrush(QtGui.QColor("#60a5fa"))
    bar_w = s * 0.28
    p.drawRoundedRect(QtCore.QRectF((s - bar_w) / 2.0, s * 0.77, bar_w, s * 0.045), s * 0.02, s * 0.02)

    p.end()
    return pix


def install_system_icons_and_desktop():
    """Saves PNG icons into XDG hicolor dirs and updates .desktop files so KDE Plasma always shows the icon."""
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
            "GenericName=ROMs del NAS en EmuDeck\n"
            "Comment=Sincroniza tus carpetas de juegos del NAS con EmuDeck\n"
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


def friendly_error(err: str, proto: str, steam_ip: str) -> str:
    e = err.lower()
    lip = steam_ip or local_ip() or "192.168.x.x"
    if "access denied" in e or ("permission denied" in e and proto == "nfs"):
        msg = (
            f"El NAS ha rechazado el permiso NFS para este dispositivo ({lip}).\n\n"
            f"Cómo solucionarlo en tu NAS:\n"
            f"• En los Permisos NFS de la carpeta compartida, añade la IP {lip} (o tu red {'.'.join(lip.split('.')[:3])}.0/24).\n"
            f"• Elige permiso de Lectura/Escritura.\n"
            f"• En 'Squash', elige «Asignar todos los usuarios a admin»."
        )
    elif "permission denied" in e or "error(13)" in e or "logon failure" in e:
        msg = "Usuario o contraseña SMB incorrectos, o sin permisos sobre esa carpeta."
    elif "no such file" in e or "error(2)" in e or "bad network name" in e:
        msg = "El NAS indica que esa carpeta no existe o no tiene activado el permiso NFS/SMB."
    elif "no route" in e or "timed out" in e or "connection refused" in e or "unreachable" in e or "error(115)" in e:
        msg = "No se puede contactar con el NAS. Comprueba que esté encendido y con el servicio NFS/SMB activo."
    else:
        msg = "No se pudo conectar con la carpeta del NAS."

    detail = err.strip()
    if detail:
        msg += f"\n\nDetalle del sistema:\n{detail}"
    return msg


# =============================================================================
# Configuration Management
# =============================================================================
DEFAULT_CFG = {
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
            raise RuntimeError(f"Error ejecutando «{' '.join(map(str, args))}»:\n{(r.stderr or r.stdout).strip()}")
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
# Systemd Templates
# =============================================================================
ENSURE_SCRIPT_CONTENT = r"""#!/bin/bash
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
    exit 0
fi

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


# =============================================================================
# Background Worker Operations
# =============================================================================
def scan_network(log, steam_ip: str):
    base_ip = steam_ip if valid_ip(steam_ip or "") else local_ip()
    if not base_ip:
        raise RuntimeError("No se pudo detectar la red local.")
    net = ipaddress.IPv4Network(f"{base_ip}/24", strict=False)
    log(f"Buscando NAS en la red {net}…")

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
        log("Verificando e instalando soporte NAS en SteamOS (" + ", ".join(pk) + ")…")
        r = root.run([ENSURE_SCRIPT], timeout=900)
        if r.returncode != 0:
            raise RuntimeError(
                "No se pudieron instalar los paquetes necesarios. Comprueba tu conexión a Internet.\n\n"
                + (r.stdout + r.stderr)[-600:]
            )
    if not nfs_installed() or ("smb" in protocols and not cifs_installed()):
        raise RuntimeError("Los paquetes cliente NFS/SMB siguen sin estar instalados.")


def write_credentials(root: Root, user: str, password: str):
    if "\n" in user or "\n" in password:
        raise RuntimeError("El usuario o la contraseña no pueden contener saltos de línea.")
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
    log(f"Consultando carpetas compartidas en {nas}…")
    r = sh([showmount, "-e", "--no-headers", nas], timeout=15)
    exports = [_parse_showmount_line(l) for l in r.stdout.splitlines() if _parse_showmount_line(l)]
    if exports:
        return exports

    # Fallback: mount NFSv4 root '/' temporarily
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
        "El NAS no ha devuelto la lista automática de carpetas.\n"
        "Escribe la ruta manualmente (ej. /volume1/Emulation en Synology/UGREEN o /Emulation en QNAP)."
    )


def list_smb_shares(log, nas_ip: str, user: str, password: str):
    nas = nas_ip.strip()
    if not shutil.which("smbclient"):
        raise RuntimeError("Escribe directamente el nombre de la carpeta compartida (ej. Emulation).")
    env = dict(os.environ, PASSWD=password or "")
    cmd = ["smbclient", "-g", "-L", f"//{nas}"] + (["-U", user] if user else ["-N"])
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
    nas = cfg["nas_ip"].strip()
    ensure_deps(log, root, protocols_in(cfg) | {share["protocol"]})
    port = 2049 if share["protocol"] == "nfs" else 445
    if not port_open(nas, port, 2.0):
        raise RuntimeError(
            f"El NAS ({nas}) no responde en el puerto {port} ({PROTO_LABEL[share['protocol']]}).\n"
            "Comprueba que esté encendido y con el servicio NFS/SMB activo."
        )
    guest_smb = False
    if share["protocol"] == "smb":
        if not cfg.get("smb_user"):
            guest_smb = True
        elif smb_password:
            write_credentials(root, cfg["smb_user"], smb_password)
            cfg["smb_password_saved"] = True
        elif root.run(["test", "-f", CRED_FILE]).returncode != 0:
            raise RuntimeError("Introduce la contraseña SMB de tu NAS.")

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
            log(f"Conectando con {spec} ({PROTO_LABEL[share['protocol']]} {ver_desc})…")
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
        raise RuntimeError(friendly_error(last_err, share["protocol"], cfg.get("steam_ip", "")))

    try:
        if not os.access(mp, os.R_OK | os.X_OK):
            raise RuntimeError(
                "Conectado al NAS, pero sin permiso de lectura.\n"
                "En los permisos NFS de tu NAS, selecciona Squash: «Asignar todos los usuarios a admin»."
            )
        tree = scan_tree(mp)
    finally:
        root.run(["umount", "-l", str(mp)])
        try:
            mp.rmdir()
        except OSError:
            pass

    return {"vers": used_vers, "remote": used_path, "tree": tree}


def plan_links(cfg: dict) -> dict:
    roms = Path(cfg["roms_path"] or detect_roms_path()).expanduser()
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
                raise RuntimeError(f"«{link.name}» está repetido en «{owner[str(link)]}» y «{s['name']}».")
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
            f"La unidad {path} no admite enlaces simbólicos (¿microSD en exFAT?). "
            "Formatéala en ext4 desde SteamOS o usa la memoria interna."
        )


def stop_units(root: Root, units: list):
    autos = [u for u in units if u.endswith(".automount")]
    mounts = [u for u in units if u.endswith(".mount")]
    if autos:
        root.run(["systemctl", "disable", "--now"] + autos)
    if mounts:
        root.run(["systemctl", "stop"] + mounts)


def trigger_and_verify_mount(s: dict, timeout_sec: int = 20) -> bool:
    """
    Triggers systemd.automount by opening and listing the directory contents (not `ls -d`),
    then verifies in /proc/mounts that the network filesystem is mounted.
    """
    mp = share_mountpoint(s)
    src = share_source_dir(s)
    if is_net_mounted(mp):
        return True
    # Listing contents (without -d) forces kernel autofs4 to trigger the systemd .mount unit
    sh(["ls", str(src)], timeout=timeout_sec)
    for _ in range(10):
        if is_net_mounted(mp):
            return True
        time.sleep(0.25)
        sh(["ls", str(mp)], timeout=5)
    return is_net_mounted(mp)


def apply_config(log, root: Root, cfg: dict, smb_password: str = None, force_deps: bool = False):
    if not cfg.get("roms_path"):
        cfg["roms_path"] = detect_roms_path()
    shares = cfg["shares"]
    if shares and not valid_host(cfg["nas_ip"]):
        raise RuntimeError("Introduce una IP o nombre de NAS válido.")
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
            raise RuntimeError("Falta la contraseña SMB de tu NAS.")

    log("Activando montaje automático en el sistema…")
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

    log("Conectando carpetas y sincronizando enlaces con EmuDeck…")
    results = []
    for s in shares:
        ok = trigger_and_verify_mount(s, timeout_sec=25)
        results.append((s["name"], ok))

    errors = apply_links(log, cfg)
    save_cfg(cfg)
    return {"results": results, "errors": errors}


def repair(log, root: Root, cfg: dict):
    log("Reparando soporte NAS de SteamOS y reactivando carpetas…")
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
    root.run(["systemctl", "disable", "--now", ENSURE_UNIT, "nas-roms-ensure-nfs.service"])
    root.run(["rm", "-f", f"{UNIT_DIR}/{ENSURE_UNIT}", f"{UNIT_DIR}/nas-roms-ensure-nfs.service"])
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
        log("Eliminando aplicación, iconos y datos de configuración…")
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
# Qt Minimalist GUI + Guided Setup Wizard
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

    class SetupWizard(QtWidgets.QDialog):
        """
        Clean 3-step Guided Wizard to configure the NAS connection and pick folders/consoles.
        Keeps all technical settings out of the main window.
        """

        def __init__(self, main, edit_share=None):
            super().__init__(main)
            self.main = main
            self.setWindowIcon(main.app_icon)
            self.is_edit = edit_share is not None
            self.share = copy.deepcopy(edit_share) if edit_share else new_share(proto="nfs")
            self.tree = {}
            self.smb_pass_value = ""

            self.setWindowTitle("Editar carpeta sincronizada" if self.is_edit else "Configurar carpeta del NAS")
            self.resize(620, 520)

            root_lay = QtWidgets.QVBoxLayout(self)
            root_lay.setContentsMargins(24, 22, 24, 20)
            root_lay.setSpacing(16)

            # Step indicator header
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

            # Stacked pages (Step 1, Step 2, Step 3)
            self.stack = QtWidgets.QStackedWidget()
            self.stack.addWidget(self._build_step1_nas())
            self.stack.addWidget(self._build_step2_folder())
            self.stack.addWidget(self._build_step3_systems())
            root_lay.addWidget(self.stack, 1)

            # Navigation footer
            nav = QtWidgets.QHBoxLayout()
            self.b_cancel = QtWidgets.QPushButton("Cancelar")
            self.b_cancel.setObjectName("SubtleBtn")
            self.b_cancel.clicked.connect(self.reject)

            self.b_back = QtWidgets.QPushButton("← Atrás")
            self.b_back.clicked.connect(self.go_back)

            self.b_next = QtWidgets.QPushButton("Siguiente →")
            self.b_next.setObjectName("PrimaryBtn")
            self.b_next.clicked.connect(self.go_next)

            nav.addWidget(self.b_cancel)
            nav.addStretch()
            nav.addWidget(self.b_back)
            nav.addWidget(self.b_next)
            root_lay.addLayout(nav)

            # If NAS IP is already known and we are editing or adding another share, we can still start at step 1
            # pre-filled, or if editing an existing share, jump to step 1 with values loaded.
            self.set_step(0)

        # ---- Step 1: NAS Connection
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

            lbl_ip = QtWidgets.QLabel("Dirección IP o nombre de tu NAS:")
            lbl_ip.setStyleSheet("font-weight:600;")
            fl.addWidget(lbl_ip)

            r_ip = QtWidgets.QHBoxLayout()
            self.nas_edit = QtWidgets.QLineEdit(self.main.cfg.get("nas_ip", ""))
            self.nas_edit.setPlaceholderText("Ej. 192.168.1.50")
            b_scan = QtWidgets.QPushButton("Buscar en la red")
            b_scan.clicked.connect(self.scan_nas)
            r_ip.addWidget(self.nas_edit, 1)
            r_ip.addWidget(b_scan)
            fl.addLayout(r_ip)

            lbl_proto = QtWidgets.QLabel("Modo de conexión:")
            lbl_proto.setStyleSheet("font-weight:600; margin-top:6px;")
            fl.addWidget(lbl_proto)

            self.r_nfs = QtWidgets.QRadioButton("NFS (Recomendado — más rápido, sin contraseñas)")
            self.r_smb = QtWidgets.QRadioButton("SMB / Samba (Con usuario y contraseña del NAS)")
            if self.share.get("protocol") == "smb":
                self.r_smb.setChecked(True)
            else:
                self.r_nfs.setChecked(True)
            self.r_nfs.toggled.connect(self._toggle_proto_box)
            fl.addWidget(self.r_nfs)
            fl.addWidget(self.r_smb)

            # NFS helper box
            self.nfs_info_box = QtWidgets.QFrame()
            self.nfs_info_box.setStyleSheet("background-color:#101722; border:1px solid #1f2d40; border-radius:8px; padding:6px;")
            n_lay = QtWidgets.QHBoxLayout(self.nfs_info_box)
            lip = local_ip() or "192.168.1.X"
            n_lbl = QtWidgets.QLabel(
                f"En los <b>Permisos NFS</b> de tu NAS, autoriza la IP de esta consola: <b style='color:#60a5fa;'>{lip}</b>"
            )
            n_lbl.setWordWrap(True)
            b_copy = QtWidgets.QPushButton("Copiar IP")
            b_copy.setObjectName("SubtleBtn")
            b_copy.clicked.connect(lambda: QtGui.QGuiApplication.clipboard().setText(lip))
            n_lay.addWidget(n_lbl, 1)
            n_lay.addWidget(b_copy)
            fl.addWidget(self.nfs_info_box)

            # SMB credentials box (hidden when NFS is selected)
            self.smb_box = QtWidgets.QWidget()
            s_lay = QtWidgets.QFormLayout(self.smb_box)
            s_lay.setContentsMargins(0, 4, 0, 0)
            self.smb_user = QtWidgets.QLineEdit(self.main.cfg.get("smb_user", ""))
            self.smb_user.setPlaceholderText("Usuario del NAS")
            self.smb_pass = QtWidgets.QLineEdit()
            self.smb_pass.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
            self.smb_pass.setPlaceholderText(
                "•••••• (guardada)" if self.main.cfg.get("smb_password_saved") else "Contraseña del NAS"
            )
            s_lay.addRow("Usuario:", self.smb_user)
            s_lay.addRow("Contraseña:", self.smb_pass)
            fl.addWidget(self.smb_box)

            lay.addWidget(card)
            lay.addStretch()
            self._toggle_proto_box()
            return w

        # ---- Step 2: NAS Folder & EmuDeck path
        def _build_step2_folder(self):
            w = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(14)

            card = QtWidgets.QFrame()
            card.setObjectName("Card")
            fl = QtWidgets.QVBoxLayout(card)
            fl.setContentsMargins(18, 18, 18, 18)
            fl.setSpacing(12)

            lbl_sh = QtWidgets.QLabel("Carpeta compartida en el NAS:")
            lbl_sh.setStyleSheet("font-weight:600;")
            fl.addWidget(lbl_sh)

            r_rem = QtWidgets.QHBoxLayout()
            self.remote_combo = QtWidgets.QComboBox()
            self.remote_combo.setEditable(True)
            self.remote_combo.setCurrentText(self.share.get("remote", ""))
            b_list = QtWidgets.QPushButton("Buscar carpetas")
            b_list.clicked.connect(self.fetch_exports)
            r_rem.addWidget(self.remote_combo, 1)
            r_rem.addWidget(b_list)
            fl.addLayout(r_rem)

            lbl_name = QtWidgets.QLabel("Nombre para identificarla:")
            lbl_name.setStyleSheet("font-weight:600; margin-top:4px;")
            fl.addWidget(lbl_name)
            self.name_edit = QtWidgets.QLineEdit(self.share.get("name", "Emulation"))
            fl.addWidget(self.name_edit)

            lbl_roms = QtWidgets.QLabel("Carpeta de ROMs de EmuDeck en esta consola:")
            lbl_roms.setStyleSheet("font-weight:600; margin-top:4px;")
            fl.addWidget(lbl_roms)

            r_roms = QtWidgets.QHBoxLayout()
            self.roms_edit = QtWidgets.QLineEdit(self.main.cfg.get("roms_path") or detect_roms_path())
            b_pick = QtWidgets.QPushButton("Cambiar…")
            b_pick.setObjectName("SubtleBtn")
            b_pick.clicked.connect(self.pick_roms_dir)
            r_roms.addWidget(self.roms_edit, 1)
            r_roms.addWidget(b_pick)
            fl.addLayout(r_roms)

            lay.addWidget(card)
            lay.addStretch()
            return w

        # ---- Step 3: Subfolder & Consoles Selection
        def _build_step3_systems(self):
            w = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 4, 0, 0)
            lay.setSpacing(10)

            sub_row = QtWidgets.QHBoxLayout()
            sub_lbl = QtWidgets.QLabel("Subcarpeta donde están las consolas:")
            sub_lbl.setStyleSheet("font-weight:600;")
            self.subdir_combo = QtWidgets.QComboBox()
            self.subdir_combo.setEditable(True)
            self.subdir_combo.currentTextChanged.connect(lambda _: self.populate_systems())
            sub_row.addWidget(sub_lbl)
            sub_row.addWidget(self.subdir_combo, 1)
            lay.addLayout(sub_row)

            flt_row = QtWidgets.QHBoxLayout()
            self.filter_edit = QtWidgets.QLineEdit()
            self.filter_edit.setPlaceholderText("Filtrar consolas (ej. switch, ps2, gc, snes…)")
            self.filter_edit.textChanged.connect(self.filter_systems)
            b_all = QtWidgets.QPushButton("Todas")
            b_all.setObjectName("SubtleBtn")
            b_all.clicked.connect(lambda: self.mark_all(True))
            b_none = QtWidgets.QPushButton("Ninguna")
            b_none.setObjectName("SubtleBtn")
            b_none.clicked.connect(lambda: self.mark_all(False))
            flt_row.addWidget(self.filter_edit, 1)
            flt_row.addWidget(b_all)
            flt_row.addWidget(b_none)
            lay.addLayout(flt_row)

            self.sys_list = QtWidgets.QListWidget()
            lay.addWidget(self.sys_list, 1)
            return w

        # ---- Wizard Logic
        def _toggle_proto_box(self):
            is_nfs = self.r_nfs.isChecked()
            self.nfs_info_box.setVisible(is_nfs)
            self.smb_box.setVisible(not is_nfs)

        def current_proto(self) -> str:
            return "nfs" if self.r_nfs.isChecked() else "smb"

        def set_step(self, idx: int):
            self.stack.setCurrentIndex(idx)
            self.b_back.setVisible(idx > 0)
            if idx == 0:
                self.lbl_step.setText("PASO 1 DE 3")
                self.lbl_title.setText("Conectar con tu NAS")
                self.lbl_sub.setText("Indica la dirección IP de tu NAS en la red local.")
                self.b_next.setText("Siguiente →")
            elif idx == 1:
                self.lbl_step.setText("PASO 2 DE 3")
                self.lbl_title.setText("Elegir carpeta del NAS")
                self.lbl_sub.setText("Selecciona qué carpeta compartida de tu NAS contiene los juegos.")
                self.b_next.setText("Conectar y ver consolas →")
                if not self.remote_combo.currentText().strip():
                    QtCore.QTimer.singleShot(100, self.fetch_exports)
            elif idx == 2:
                self.lbl_step.setText("PASO 3 DE 3")
                self.lbl_title.setText("Consolas a sincronizar")
                self.lbl_sub.setText("Marca las consolas que quieres enlazar en EmuDeck. Tus carpetas locales se respaldarán sin borrar nada.")
                self.b_next.setText("Guardar y Sincronizar")

        def go_back(self):
            idx = self.stack.currentIndex()
            if idx > 0:
                self.set_step(idx - 1)

        def go_next(self):
            idx = self.stack.currentIndex()
            if idx == 0:
                host = self.nas_edit.text().strip()
                if not valid_host(host):
                    QtWidgets.QMessageBox.warning(self, APP_TITLE, "Introduce una IP válida para el NAS (ej. 192.168.1.50).")
                    return
                self.main.cfg["nas_ip"] = host
                self.main.cfg["smb_user"] = self.smb_user.text().strip()
                self.smb_pass_value = self.smb_pass.text()
                self.share["protocol"] = self.current_proto()
                self.set_step(1)
            elif idx == 1:
                rem = self.remote_combo.currentText().strip()
                if not rem:
                    QtWidgets.QMessageBox.warning(self, APP_TITLE, "Selecciona o escribe la carpeta compartida del NAS.")
                    return
                self.share["remote"] = rem
                self.share["name"] = self.name_edit.text().strip() or Path(rem).name or "Emulation"
                self.main.cfg["roms_path"] = self.roms_edit.text().strip() or detect_roms_path()
                if not self.main.ensure_root(self):
                    return
                self.main.run_task(
                    "Conectando con el NAS…",
                    probe_share,
                    (self.main.root, self.main.cfg, self.share, self.smb_pass_value),
                    self._on_probed,
                    parent=self,
                )
            elif idx == 2:
                systems = [
                    self.sys_list.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.sys_list.count())
                    if self.sys_list.item(i).checkState() == Qt.CheckState.Checked
                ]
                if not systems:
                    QtWidgets.QMessageBox.warning(self, APP_TITLE, "Marca al menos una consola de la lista.")
                    return
                sub = self.subdir_combo.currentText().strip()
                self.share["subdir"] = "" if sub in ("", ".") else sub.strip("/")
                self.share["mode"] = "systems"
                self.share["systems"] = systems
                if not self.is_edit:
                    base = sanitize_id(self.share["name"])
                    ids = {x["id"] for x in self.main.cfg["shares"]}
                    self.share["id"] = base
                    n = 2
                    while self.share["id"] in ids:
                        self.share["id"] = f"{base}_{n}"
                        n += 1
                self.accept()

        def scan_nas(self):
            self.main.run_task("Buscando NAS en tu red local…", scan_network, (local_ip(),), self._on_scan_done, parent=self)

        def _on_scan_done(self, found: list):
            if not found:
                QtWidgets.QMessageBox.information(self, APP_TITLE, "No se detectó ningún NAS automáticamente. Escribe su IP manualmente.")
                return
            if len(found) == 1:
                self.nas_edit.setText(found[0]["ip"])
                return
            items = [f"{f['ip']}  {f.get('host') or ''}".strip() for f in found]
            sel, ok = QtWidgets.QInputDialog.getItem(self, APP_TITLE, "Selecciona tu NAS:", items, 0, False)
            if ok and sel:
                self.nas_edit.setText(sel.split()[0])

        def fetch_exports(self):
            host = self.main.cfg.get("nas_ip", "").strip()
            if not valid_host(host):
                return
            if self.current_proto() == "nfs":
                if not self.main.ensure_root(self):
                    return
                self.main.run_task(
                    "Buscando carpetas en el NAS…",
                    list_nfs_exports,
                    (self.main.root, host),
                    self._on_exports,
                    parent=self,
                )
            else:
                self.main.run_task(
                    "Buscando carpetas SMB…",
                    list_smb_shares,
                    (host, self.main.cfg.get("smb_user", ""), self.smb_pass_value),
                    self._on_exports,
                    parent=self,
                )

        def _on_exports(self, items: list):
            cur = self.remote_combo.currentText().strip()
            self.remote_combo.clear()
            self.remote_combo.addItems(items)
            self.remote_combo.setCurrentText(cur if cur in items else (items[0] if items else cur))
            if items and not self.name_edit.text().strip():
                self.name_edit.setText(Path(self.remote_combo.currentText()).name or "Emulation")

        def pick_roms_dir(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, "Carpeta ROMs de EmuDeck", self.roms_edit.text() or str(HOME))
            if d:
                self.roms_edit.setText(d)

        def _on_probed(self, res: dict):
            self.tree = res["tree"]
            self.share["vers"] = res.get("vers", "")
            if res.get("remote"):
                self.share["remote"] = res["remote"]
                self.remote_combo.setCurrentText(res["remote"])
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
                checked = (n in prev) if prev else (in_emu or n.lower() in KNOWN_SYSTEMS)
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

    class MainWindow(QtWidgets.QMainWindow):
        """
        Minimalist, clean home window showing only synced folders, their live state,
        and quick action buttons.
        """

        def __init__(self, app_icon: "QtGui.QIcon"):
            super().__init__()
            self.app_icon = app_icon
            self.setWindowIcon(app_icon)
            self.cfg = load_cfg()
            self.root = Root()
            self.tasks = []
            self.status = None
            self.first_run_checked = False

            self.setWindowTitle(APP_TITLE)
            self.resize(680, 480)
            self.build_ui()
            self.render_shares()
            QtCore.QTimer.singleShot(200, self.refresh_status)

        def build_ui(self):
            central = QtWidgets.QWidget()
            self.setCentralWidget(central)
            lay = QtWidgets.QVBoxLayout(central)
            lay.setContentsMargins(24, 22, 24, 20)
            lay.setSpacing(16)

            # Minimalist Header
            hdr = QtWidgets.QHBoxLayout()
            title_col = QtWidgets.QVBoxLayout()
            title_col.setSpacing(2)
            lbl_title = QtWidgets.QLabel(APP_TITLE)
            lbl_title.setObjectName("Title")
            lbl_sub = QtWidgets.QLabel("Tus carpetas de juegos del NAS sincronizadas con EmuDeck")
            lbl_sub.setObjectName("Muted")
            title_col.addWidget(lbl_title)
            title_col.addWidget(lbl_sub)
            hdr.addLayout(title_col, 1)

            self.nas_pill = QtWidgets.QLabel("Comprobando…")
            self.nas_pill.setStyleSheet(
                "background-color:#161d28; border:1px solid #263244; color:#8b98a9; border-radius:12px; padding:5px 12px; font-size:12px; font-weight:600;"
            )
            hdr.addWidget(self.nas_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            lay.addLayout(hdr)

            # Alert Banner (Only visible if SteamOS update wiped nfs-utils)
            self.banner = QtWidgets.QLabel()
            self.banner.setWordWrap(True)
            self.banner.setStyleSheet(
                "background-color:#2c1d11; color:#fcd34d; border:1px solid #b45309; padding:10px 14px; border-radius:10px;"
            )
            self.banner.hide()
            lay.addWidget(self.banner)

            # Scrollable area for Synced Folder Cards
            self.scroll = QtWidgets.QScrollArea()
            self.scroll.setWidgetResizable(True)
            self.cards_container = QtWidgets.QWidget()
            self.cards_layout = QtWidgets.QVBoxLayout(self.cards_container)
            self.cards_layout.setContentsMargins(0, 0, 0, 0)
            self.cards_layout.setSpacing(10)
            self.scroll.setWidget(self.cards_container)
            lay.addWidget(self.scroll, 1)

            # Clean Bottom Bar
            bot = QtWidgets.QHBoxLayout()
            bot.setSpacing(10)

            self.b_add = QtWidgets.QPushButton("＋ Añadir carpeta")
            self.b_add.setObjectName("PrimaryBtn")
            self.b_add.clicked.connect(self.on_add_share)

            self.b_repair = QtWidgets.QPushButton("Reparar conexión")
            self.b_repair.setToolTip("Reinstala el soporte NFS/SMB tras actualizar SteamOS y vuelve a montar tus carpetas")
            self.b_repair.clicked.connect(self.on_repair)

            self.b_uninstall = QtWidgets.QPushButton("Desinstalar")
            self.b_uninstall.setObjectName("DangerSubtleBtn")
            self.b_uninstall.clicked.connect(self.on_uninstall)

            bot.addWidget(self.b_add)
            bot.addWidget(self.b_repair)
            bot.addStretch()
            bot.addWidget(self.b_uninstall)
            lay.addLayout(bot)

        # ---- Rendering Synced Share Cards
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

                t = QtWidgets.QLabel("Aún no has sincronizado ninguna carpeta")
                t.setObjectName("SectionTitle")
                t.setAlignment(Qt.AlignmentFlag.AlignCenter)

                s = QtWidgets.QLabel(
                    "Conecta la carpeta de ROMs de tu NAS mediante el asistente paso a paso.\n"
                    "Tus juegos estarán disponibles automáticamente cada vez que enciendas la consola."
                )
                s.setObjectName("Muted")
                s.setAlignment(Qt.AlignmentFlag.AlignCenter)
                s.setWordWrap(True)

                b = QtWidgets.QPushButton("Comenzar configuración guiada")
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

                # Left info column
                info_col = QtWidgets.QVBoxLayout()
                info_col.setSpacing(4)

                top_row = QtWidgets.QHBoxLayout()
                top_row.setSpacing(10)
                name_lbl = QtWidgets.QLabel(sh_cfg["name"])
                name_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#f8fafc;")

                st_info = (self.status or {}).get("shares", {}).get(sh_cfg["id"], {})
                if st_info.get("mounted"):
                    badge_txt, badge_css = "● Sincronizada", "color:#34d399; font-weight:600; font-size:12px;"
                elif self.status is None:
                    badge_txt, badge_css = "● Comprobando…", "color:#8b98a9; font-size:12px;"
                else:
                    badge_txt, badge_css = "○ Desconectada", "color:#f87171; font-weight:600; font-size:12px;"

                badge = QtWidgets.QLabel(badge_txt)
                badge.setStyleSheet(badge_css)
                top_row.addWidget(name_lbl)
                top_row.addWidget(badge)
                top_row.addStretch()
                info_col.addLayout(top_row)

                rem_path = f"{self.cfg.get('nas_ip', '')}:{sh_cfg['remote']}"
                if sh_cfg.get("subdir"):
                    rem_path += f"/{sh_cfg['subdir']}"
                sys_list = sh_cfg.get("systems", [])
                sys_preview = ", ".join(sys_list[:6]) + (f" (+{len(sys_list) - 6} más)" if len(sys_list) > 6 else "")
                sub_lbl = QtWidgets.QLabel(f"{PROTO_LABEL[sh_cfg['protocol']]}  ·  {rem_path}\n{len(sys_list)} consolas: {sys_preview}")
                sub_lbl.setObjectName("Muted")
                sub_lbl.setWordWrap(True)
                info_col.addWidget(sub_lbl)

                cl.addLayout(info_col, 1)

                # Right action buttons
                btn_col = QtWidgets.QHBoxLayout()
                btn_col.setSpacing(6)

                b_open = QtWidgets.QPushButton("Abrir")
                b_open.setObjectName("SubtleBtn")
                b_open.clicked.connect(lambda _=False, s=sh_cfg: open_in_file_manager(share_source_dir(s)))

                b_edit = QtWidgets.QPushButton("Configurar")
                b_edit.setObjectName("SubtleBtn")
                b_edit.clicked.connect(lambda _=False, i=idx: self.on_edit_share(i))

                b_del = QtWidgets.QPushButton("Quitar")
                b_del.setObjectName("DangerSubtleBtn")
                b_del.clicked.connect(lambda _=False, i=idx: self.on_remove_share(i))

                btn_col.addWidget(b_open)
                btn_col.addWidget(b_edit)
                btn_col.addWidget(b_del)
                cl.addLayout(btn_col)

                self.cards_layout.addWidget(card)

            self.cards_layout.addStretch()

        # ---- Status & First-Run
        def refresh_status(self):
            t = Task(get_status, (copy.deepcopy(self.cfg),))
            self.tasks.append(t)
            t.ok.connect(self.on_status_ready)
            t.finished.connect(lambda: t in self.tasks and self.tasks.remove(t))
            t.start()

        def on_status_ready(self, st: dict):
            self.status = st
            nas_ip = self.cfg.get("nas_ip", "").strip()
            if not nas_ip:
                self.nas_pill.setText("Sin configurar")
                self.nas_pill.setStyleSheet(
                    "background-color:#161d28; border:1px solid #263244; color:#8b98a9; border-radius:12px; padding:5px 12px; font-size:12px;"
                )
            elif st["nas"]:
                self.nas_pill.setText(f"● NAS conectado ({nas_ip})")
                self.nas_pill.setStyleSheet(
                    "background-color:#0d2821; border:1px solid #10b981; color:#34d399; border-radius:12px; padding:5px 12px; font-size:12px; font-weight:600;"
                )
            else:
                self.nas_pill.setText(f"○ NAS no disponible ({nas_ip})")
                self.nas_pill.setStyleSheet(
                    "background-color:#2c1219; border:1px solid #f43f5e; color:#fb7185; border-radius:12px; padding:5px 12px; font-size:12px; font-weight:600;"
                )

            if st.get("deps_missing"):
                self.banner.setText(
                    "Falta el soporte de red en SteamOS (habitual tras actualizar la consola). "
                    "Pulsa «Reparar conexión» abajo para restaurarlo."
                )
                self.banner.show()
            else:
                self.banner.hide()

            self.render_shares()

            if not self.first_run_checked:
                self.first_run_checked = True
                if not st["nfs"]:
                    QtCore.QTimer.singleShot(150, self.prompt_first_run_deps)

        def prompt_first_run_deps(self):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setWindowIcon(self.app_icon)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Information)
            msg.setText("<b>Preparar soporte para NAS en SteamOS</b>")
            msg.setInformativeText(
                "Es necesario instalar el cliente de red de SteamOS (nfs-utils) para conectar con tu NAS.\n\n"
                "¿Quieres instalarlo automáticamente ahora?"
            )
            b_yes = msg.addButton("Instalar ahora", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            msg.addButton("Más tarde", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()
            if msg.clickedButton() == b_yes and self.ensure_root():
                self.run_task(
                    "Instalando soporte NAS en SteamOS…",
                    ensure_deps,
                    (self.root, {"nfs", "smb"}, True),
                    lambda _: self.refresh_status(),
                )

        # ---- Task Runner & Sudo
        def set_busy(self, busy: bool):
            for b in (self.b_add, self.b_repair, self.b_uninstall):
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
            t = Task(fn, args)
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
                    f"Tu usuario de SteamOS («{USER}») aún no tiene contraseña sudo.\n"
                    "¿Quieres crear una ahora? Se abrirá una terminal: escríbela dos veces.",
                )
                if r != QtWidgets.QMessageBox.StandardButton.Yes:
                    return False
                if shutil.which("konsole"):
                    subprocess.run(["konsole", "--nofork", "-e", "bash", "-c", 'passwd; echo; read -rp "Pulsa Intro para cerrar..." _'])
                else:
                    return False
            for _ in range(3):
                pw, ok = QtWidgets.QInputDialog.getText(
                    parent,
                    APP_TITLE,
                    f"Contraseña de administración (sudo) de «{USER}»:",
                    QtWidgets.QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return False
                if self.root.validate(pw):
                    return True
                QtWidgets.QMessageBox.warning(parent, APP_TITLE, "Contraseña incorrecta.")
            return False

        # ---- Actions
        def on_add_share(self):
            wiz = SetupWizard(self)
            if wiz.exec():
                self.cfg["shares"].append(wiz.share)
                save_cfg(self.cfg)
                if self.ensure_root():
                    self.run_task(
                        "Sincronizando carpetas con EmuDeck…",
                        apply_config,
                        (self.root, self.cfg, wiz.smb_pass_value),
                        lambda _: self.refresh_status(),
                    )

        def on_edit_share(self, index: int):
            wiz = SetupWizard(self, edit_share=self.cfg["shares"][index])
            if wiz.exec():
                self.cfg["shares"][index] = wiz.share
                save_cfg(self.cfg)
                if self.ensure_root():
                    self.run_task(
                        "Actualizando sincronización…",
                        apply_config,
                        (self.root, self.cfg, wiz.smb_pass_value),
                        lambda _: self.refresh_status(),
                    )

        def on_remove_share(self, index: int):
            s = self.cfg["shares"][index]
            if (
                QtWidgets.QMessageBox.question(
                    self,
                    APP_TITLE,
                    f"¿Dejar de sincronizar la carpeta «{s['name']}» y restaurar sus carpetas locales en EmuDeck?",
                )
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return
            if not self.ensure_root():
                return
            del self.cfg["shares"][index]
            save_cfg(self.cfg)
            self.run_task(
                "Actualizando carpetas…",
                apply_config,
                (self.root, self.cfg, None),
                lambda _: self.refresh_status(),
            )

        def on_repair(self):
            if not self.ensure_root():
                return
            self.run_task(
                "Reparando conexión y verificando carpetas…",
                repair,
                (self.root, self.cfg),
                self._on_repaired,
            )

        def _on_repaired(self, res: dict):
            self.refresh_status()
            bad = [n for n, ok in res.get("results", []) if not ok]
            if bad:
                QtWidgets.QMessageBox.warning(
                    self,
                    APP_TITLE,
                    "Se han reinstalado los paquetes del sistema, pero no se pudo conectar con: " + ", ".join(bad),
                )
            else:
                QtWidgets.QMessageBox.information(
                    self,
                    APP_TITLE,
                    "Conexión reparada y todas las carpetas sincronizadas correctamente.",
                )

        def on_uninstall(self):
            msg = QtWidgets.QMessageBox(self)
            msg.setWindowTitle(APP_TITLE)
            msg.setWindowIcon(self.app_icon)
            msg.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            msg.setText("<b>Desinstalar EmuNAS</b>")
            msg.setInformativeText(
                "• <b>Solo desconectar el NAS:</b> quita los montajes automáticos y devuelve las carpetas originales a EmuDeck.\n\n"
                "• <b>Borrar todo por completo:</b> restaura EmuDeck y además elimina la aplicación, sus iconos y sus datos."
            )
            b_mounts = msg.addButton("Solo desconectar el NAS", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            b_purge = msg.addButton("Borrar todo por completo", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            b_cancel = msg.addButton("Cancelar", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg.exec()

            clicked = msg.clickedButton()
            if clicked == b_cancel or clicked not in (b_mounts, b_purge):
                return
            purge = clicked == b_purge
            if not self.ensure_root():
                return

            def done(purged):
                if purged:
                    QtWidgets.QMessageBox.information(
                        self, APP_TITLE, "EmuNAS se ha desinstalado por completo. La ventana se cerrará."
                    )
                    QtWidgets.QApplication.quit()
                else:
                    self.refresh_status()

            self.run_task("Desinstalando y restaurando carpetas…", uninstall, (self.root, self.cfg, purge), done)


# =============================================================================
# CLI & Entry Point
# =============================================================================
def run_cli(args) -> int:
    cfg = load_cfg()
    if args.status:
        st = get_status(print, cfg)
        print(f"=== {APP_TITLE} v{VERSION} ===")
        print(f"NAS Host:     {cfg.get('nas_ip') or '(not set)'}")
        print(f"NAS Online:   {'YES' if st['nas'] else 'NO'}")
        print(f"NFS Client:   {'Installed' if st['nfs'] else 'Missing'}")
        for s in cfg.get("shares", []):
            info = st["shares"].get(s["id"], {})
            state = "MOUNTED" if info.get("mounted") else "UNMOUNTED"
            print(f"  - {s['name']} ({s['remote']}): {state}")
        return 0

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
            # Another instance holds the lock -> tell it to raise its window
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
            except BlockingIOError:
                pass
            except OSError:
                pass

        self.timer.timeout.connect(check_incoming)
        self.timer.start()


def main():
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} — NAS ROMs Mounter for EmuDeck & SteamOS")
    parser.add_argument("--status", action="store_true", help="Show current mount status")
    parser.add_argument("--repair", action="store_true", help="Repair packages and remount")
    parser.add_argument("--apply", action="store_true", help="Apply saved configuration")
    parser.add_argument("--uninstall", action="store_true", help="Remove mounts and restore EmuDeck folders")
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {VERSION}")
    args = parser.parse_args()

    if os.geteuid() == 0:
        print("Ejecuta EmuNAS con tu usuario normal (deck), no como root.")
        sys.exit(1)

    if args.status or args.repair or args.apply or args.uninstall:
        sys.exit(run_cli(args))

    if QtWidgets is None:
        print("Error: PySide6 o PyQt6 es necesario para abrir la ventana gráfica.", file=sys.stderr)
        sys.exit(1)

    single = SingleInstance()
    if not single.try_acquire_or_raise():
        sys.exit(0)

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setDesktopFileName(APP_ID)
    app.setStyleSheet(MINIMAL_QSS)

    icon = create_app_icon()
    app.setWindowIcon(icon)
    install_system_icons_and_desktop()

    w = MainWindow(icon)
    single.watch_window(w)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
