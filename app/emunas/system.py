"""System utilities, hardware detection, logging, and privilege escalation (sudo)."""
import getpass
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

HOME = Path.home()
USER = os.environ.get("USER") or getpass.getuser()
UID, GID = os.getuid(), os.getgid()

CONF_DIR = HOME / ".config" / "nas-roms"
LOG_FILE = CONF_DIR / "nas-roms.log"


def write_log(msg: str) -> None:
    try:
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            for line in msg.rstrip().splitlines():
                f.write(f"[{ts}] {line}\n")
    except OSError:
        pass


def read_logs(max_lines: int = 250) -> str:
    try:
        if not LOG_FILE.is_file():
            return ""
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])
    except OSError:
        return ""


def sh(args, timeout: Optional[float] = None, input: Optional[str] = None, env=None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            args,
            input=input,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "Timeout exceeded")
    except OSError as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))


def bin_exists(name: str) -> bool:
    return bool(
        shutil.which(name)
        or any(os.path.exists(f"{d}/{name}") for d in ("/usr/bin", "/usr/sbin", "/sbin"))
    )


def nfs_installed() -> bool:
    return bin_exists("mount.nfs")


def cifs_installed() -> bool:
    return bin_exists("mount.cifs")


def valid_ip(ip: str) -> bool:
    try:
        socket.inet_aton(ip.strip())
        return len(ip.strip().split(".")) == 4
    except OSError:
        return False


def valid_host(host: str) -> bool:
    h = host.strip()
    if not h or len(h) > 253 or any(c.isspace() for c in h):
        return False
    if valid_ip(h):
        return True
    return bool(re.match(r"^[A-Za-z0-9]([A-Za-z0-9\-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9\-]*[A-Za-z0-9])?)*$", h))


def local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""


def sanitize_id(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", name).strip("_") or "share"


def ignored_dir(name: str) -> bool:
    return name.startswith((".", "@", "#")) or name in ("System Volume Information", "$RECYCLE.BIN")


def open_in_file_manager(path: Path) -> None:
    if bin_exists("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def has_password() -> bool:
    if sh(["sudo", "-n", "true"], timeout=5).returncode == 0:
        return True
    r = sh(["passwd", "-S", USER], timeout=5)
    return " NP " not in r.stdout


def detect_hardware_profile(override: str = "") -> str:
    """Detects Steam Deck (Jupiter/Galileo or 1280x800) vs Steam Machine / Desktop PC."""
    if override in ("steam_deck", "steam_machine"):
        return override
    dmi_paths = (
        Path("/sys/class/dmi/id/product_name"),
        Path("/sys/class/dmi/id/board_name"),
        Path("/sys/devices/virtual/dmi/id/product_name"),
    )
    for p in dmi_paths:
        try:
            if p.is_file():
                val = p.read_text(encoding="utf-8", errors="ignore").strip().lower()
                if any(k in val for k in ("jupiter", "galileo", "steam deck", "steamdeck")):
                    return "steam_deck"
        except OSError:
            pass
    # Fallback check for Deck user + 1280x800 display
    if USER == "deck":
        return "steam_deck"
    return "steam_machine"


class Root:
    """Privilege escalation helper via sudo."""

    def __init__(self):
        self.password: Optional[str] = None
        self.nopasswd: bool = False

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

    def run(self, args, timeout: int = 120) -> subprocess.CompletedProcess:
        if self.nopasswd:
            r = sh(["sudo", "-n"] + list(args), timeout=timeout)
        else:
            r = sh(["sudo", "-k", "-S", "-p", ""] + list(args), input=(self.password or "") + "\n", timeout=timeout)
        write_log(f"# {' '.join(map(str, args))} -> {r.returncode}")
        if r.stdout.strip() or r.stderr.strip():
            write_log((r.stdout + r.stderr).strip())
        return r

    def run_ok(self, args, timeout: int = 120) -> subprocess.CompletedProcess:
        r = self.run(args, timeout)
        if r.returncode != 0:
            raise RuntimeError(f"Command failed «{' '.join(map(str, args))}»:\n{(r.stderr or r.stdout).strip()}")
        return r

    def write_file(self, dest: str, content: str, mode: str = "0644") -> None:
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
