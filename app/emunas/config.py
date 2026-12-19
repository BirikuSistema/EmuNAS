"""Configuration, path resolution, and v3.x/v4.x -> v5.0 migration."""
import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

from .i18n import detect_default_lang
from .system import CONF_DIR, GID, HOME, UID, sanitize_id

CONF_FILE = CONF_DIR / "config.json"
CONF_BACKUP_FILE = CONF_DIR / "config.json.bak"
SGDB_KEY_FILE = CONF_DIR / "steamgriddb_api_key"
STEAM_LIBRARY_CACHE_FILE = CONF_DIR / "steam_library_cache.json"
APPIMAGE_PATH_FILE = CONF_DIR / "appimage_path"
MOUNT_BASE = HOME / "mounts" / "NAS"
USER_PLACES_FILE = HOME / ".local" / "share" / "user-places.xbel"

SYS_DIR = "/etc/nas-roms"
ENSURE_SCRIPT = f"{SYS_DIR}/ensure-deps.sh"
PKG_FILE = f"{SYS_DIR}/packages"
UNITS_FILE = f"{SYS_DIR}/units"
USER_ENV_FILE = f"{SYS_DIR}/user_env"
CRED_FILE = f"{SYS_DIR}/smb-credentials"
ENSURE_UNIT = "nas-roms-ensure-deps.service"
ENSURE_TIMER = "nas-roms-ensure-deps.timer"
SAVES_SYNC_SERVICE = "nas-roms-saves-sync.service"
SAVES_SYNC_TIMER = "nas-roms-saves-sync.timer"
UNIT_DIR = "/etc/systemd/system"

DEFAULT_SAVES_SYNC_INTERVAL = 5
MAX_SAVES_BACKUPS = 20
LEGACY_SAVES_BACKUP_DIR = CONF_DIR / "saves_backups"

NFS_VERSIONS = ["4.2", "4.1", "4", "3"]
SMB_VERSIONS = ["3.1.1", "3.0", "2.1", ""]
PROTO_LABEL = {"nfs": "NFS", "smb": "SMB"}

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
    "emulators",
}

DEFAULT_BIOS_SUBDIRS = [
    "switch/keys",
    "switch/firmware",
    "switch2/keys",
    "switch2/firmware",
    "psx",
    "ps2",
    "ps3",
    "ps4/sys_modules",
    "gc",
    "wiiu",
    "xbox",
]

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
    "sfc": "Super Famicom",
    "sg-1000": "Sega SG-1000",
    "snes": "Super Nintendo",
    "switch": "Nintendo Switch",
    "switch2": "Nintendo Switch 2",
    "tg16": "TurboGrafx-16",
    "tg-cd": "TurboGrafx-CD",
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
KNOWN_SYSTEMS = set(SYSTEM_NAMES)


def default_cfg() -> dict[str, Any]:
    return {
        "schema_version": 5,
        "nas_ip": "",
        "steam_ip": "",
        "smb_user": "",
        "smb_password_saved": False,
        "roms_path": "",
        "lang": detect_default_lang(),
        "hardware_profile": "",
        "saves_sync_interval_min": DEFAULT_SAVES_SYNC_INTERVAL,
        "max_saves_backups": MAX_SAVES_BACKUPS,
        "shares": [],
        "links": [],
        "installed_units": [],
        "emulators": {},
        "custom_emulators": [],
        "steam": {
            "api_key": "",
            "excluded_games": [],
            "managed_appids": [],
            "use_collections": True,
            "include_emulators": True,
            "console_collections": {},
            "game_collections": {},
            "custom_collections": [],
            "last_sync": "",
        },
        "ignored_migration_path": "",
        "last_saves_sync": "",
    }


def get_saves_sync_interval(cfg: Optional[dict] = None) -> int:
    """Returns validated auto-sync interval in minutes (1..360)."""
    try:
        val = int((cfg or {}).get("saves_sync_interval_min", DEFAULT_SAVES_SYNC_INTERVAL))
    except (TypeError, ValueError):
        val = DEFAULT_SAVES_SYNC_INTERVAL
    return max(1, min(360, val))


def get_max_saves_backups(cfg: Optional[dict] = None) -> int:
    """Returns validated backup retention count (1..200)."""
    try:
        val = int((cfg or {}).get("max_saves_backups", MAX_SAVES_BACKUPS))
    except (TypeError, ValueError):
        val = MAX_SAVES_BACKUPS
    return max(1, min(200, val))


def _can_write_and_symlink_dir(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        test_link = p / f".emunas_perm_{os.getpid()}"
        if test_link.is_symlink() or test_link.exists():
            test_link.unlink(missing_ok=True)
        os.symlink("/tmp", test_link)
        test_link.unlink(missing_ok=True)
        return True
    except OSError:
        return False


_DETECTED_ROMS_CACHE: Optional[str] = None


def _is_forbidden_base(p: Path) -> bool:
    s = os.path.abspath(str(p)).rstrip("/")
    return s in ("/", "/run", "/run/media", "/run/media/deck", "/mnt", "/media")


def read_emudeck_settings_roms_path(settings_files=None) -> Optional[str]:
    if settings_files is None:
        settings_files = [
            HOME / "emudeck" / "settings.sh",
            HOME / ".config" / "EmuDeck" / "settings.sh",
        ]
    for sf in settings_files:
        try:
            sf_path = Path(sf)
            if not sf_path.is_file():
                continue
            txt = sf_path.read_text(encoding="utf-8", errors="ignore")
            m_emu = re.search(r'^\s*emulationPath\s*=\s*["\']?([^"\'\n\r]+)', txt, re.M)
            emu_val = ""
            if m_emu:
                emu_val = os.path.expandvars(m_emu.group(1).strip()).replace("$HOME", str(HOME))
            m_roms = re.search(r'^\s*romsPath\s*=\s*["\']?([^"\'\n\r]+)', txt, re.M)
            raw = ""
            if m_roms:
                raw = m_roms.group(1).strip()
                if emu_val:
                    raw = raw.replace("${emulationPath}", emu_val).replace("$emulationPath", emu_val)
                raw = os.path.expandvars(raw).replace("$HOME", str(HOME))
            elif emu_val:
                raw = emu_val
            if not raw or "$" in raw:
                continue
            p = Path(raw).expanduser()
            if _is_forbidden_base(p):
                continue
            if p.name != "roms":
                if (p / "roms").is_dir() or p.name.lower() == "emulation":
                    p = p / "roms"
                else:
                    continue
            if _is_forbidden_base(p.parent):
                continue
            return str(p)
        except OSError:
            pass
    return None


def detect_roms_path(settings_files=None) -> str:
    global _DETECTED_ROMS_CACHE
    if settings_files is None and _DETECTED_ROMS_CACHE:
        return _DETECTED_ROMS_CACHE
    emudeck_roms = read_emudeck_settings_roms_path(settings_files=settings_files)
    if emudeck_roms and _can_write_and_symlink_dir(Path(emudeck_roms)):
        if settings_files is None:
            _DETECTED_ROMS_CACHE = emudeck_roms
        return emudeck_roms
    for c in (HOME / "Emulation" / "roms", Path("/run/media/mmcblk0p1/Emulation/roms")):
        if c.exists() and _can_write_and_symlink_dir(c):
            if settings_files is None:
                _DETECTED_ROMS_CACHE = str(c)
            return str(c)
    default_p = str(HOME / "Emulation" / "roms")
    if settings_files is None:
        _DETECTED_ROMS_CACHE = default_p
    return default_p


def resolve_writable_roms_path(cfg: dict) -> str:
    """Returns cfg['roms_path'] if writable, otherwise falls back to detect_roms_path() (e.g., if an SD card was removed)."""
    cur = (cfg.get("roms_path") or "").strip()
    if cur:
        p = Path(cur).expanduser()
        if not _is_forbidden_base(p) and not _is_forbidden_base(p.parent) and _can_write_and_symlink_dir(p):
            return cur
    fallback = detect_roms_path()
    cfg["roms_path"] = fallback
    return fallback


def list_emulation_storage_locations(media_roots=None) -> list[tuple[str, str]]:
    """Returns [(label, emulation_dir_path)] with Home first plus any mounted writable SD cards."""
    home_emu = str(HOME / "Emulation")
    locs: list[tuple[str, str]] = [("Home (~/Emulation)", home_emu)]
    seen = {os.path.abspath(home_emu)}

    roots = media_roots if media_roots is not None else [
        Path("/run/media/mmcblk0p1"),
        Path(f"/run/media/{os.environ.get('USER', 'deck')}"),
        Path("/run/media"),
    ]
    for r in roots:
        try:
            r_path = Path(r)
            if not r_path.is_dir():
                continue
            # Direct mountpoint like /run/media/mmcblk0p1
            if r_path.name == "mmcblk0p1" and os.access(r_path, os.W_OK):
                cand = str(r_path / "Emulation")
                if os.path.abspath(cand) not in seen:
                    seen.add(os.path.abspath(cand))
                    locs.append((f"SD ({r_path.name})", cand))
                continue
            # Subdirectories under /run/media/<user>/
            for e in sorted(os.scandir(r_path), key=lambda x: x.name.lower()):
                if not e.is_dir(follow_symlinks=False) or e.name.startswith("."):
                    continue
                p = Path(e.path)
                if _is_forbidden_base(p) or not os.access(p, os.W_OK):
                    continue
                cand = str(p / "Emulation")
                if os.path.abspath(cand) not in seen:
                    seen.add(os.path.abspath(cand))
                    locs.append((f"SD / External ({e.name})", cand))
        except OSError:
            pass
    return locs


def emulation_base_dir(cfg: Optional[dict] = None) -> Path:
    raw = (cfg or {}).get("roms_path") or detect_roms_path()
    roms = Path(raw).expanduser()
    base = roms.parent if roms.name.lower() == "roms" else roms
    base_str = os.path.abspath(str(base))
    if _is_forbidden_base(base):
        return HOME / "Emulation"
    # If pointing to removable media (/run/media/...) that is no longer mounted, fall back to ~/Emulation
    if base_str.startswith(("/run/media/", "/media/")) and not base.exists():
        return HOME / "Emulation"
    return base


def emulators_dir(cfg: Optional[dict] = None) -> Path:
    """Always returns a writable local directory for AppImage binaries (falls back to ~/Emulation/emulators)."""
    base = emulation_base_dir(cfg)
    cand = base / "emulators"
    try:
        if not _is_forbidden_base(base):
            if cand.is_dir() and os.access(cand, os.W_OK):
                return cand
            if base.is_dir() and os.access(base, os.W_OK):
                return cand
            if str(base).startswith(str(HOME)):
                return cand
    except OSError:
        pass
    return HOME / "Emulation" / "emulators"


def storage_dir(cfg: Optional[dict] = None) -> Path:
    return emulation_base_dir(cfg) / "storage"


def bios_dir(cfg: Optional[dict] = None) -> Path:
    return emulation_base_dir(cfg) / "bios"


def detect_saves_path(cfg: Optional[dict] = None) -> Path:
    return emulation_base_dir(cfg) / "saves"


def downloaded_media_dir(cfg: Optional[dict] = None) -> Path:
    return emulation_base_dir(cfg) / "downloaded_media"


def migrate_config(raw: dict[str, Any]) -> dict[str, Any]:
    """Upgrades v3.x / v4.x config.json to v5.0 single-Emulation RW cleanly without losing user data."""
    cfg = default_cfg()
    if not isinstance(raw, dict):
        return cfg

    for k in (
        "nas_ip",
        "steam_ip",
        "smb_user",
        "smb_password_saved",
        "roms_path",
        "lang",
        "hardware_profile",
        "links",
        "installed_units",
        "ignored_migration_path",
        "last_saves_sync",
    ):
        if k in raw:
            cfg[k] = raw[k]

    cfg["saves_sync_interval_min"] = get_saves_sync_interval(raw)
    cfg["max_saves_backups"] = get_max_saves_backups(raw)

    shares_out = []
    for sh_item in raw.get("shares", []):
        if not isinstance(sh_item, dict):
            continue
        if sh_item.get("dolphin_only"):
            continue
        cleaned = copy.deepcopy(sh_item)
        for obsolete in ("offline_roms", "read_only", "dolphin_only", "mode", "target", "systems", "sync_all_roms"):
            cleaned.pop(obsolete, None)
        cleaned.setdefault("dolphin_bookmark", True)
        shares_out.append(cleaned)
    cfg["shares"] = shares_out[:1]

    if isinstance(raw.get("emulators"), dict):
        cfg["emulators"] = copy.deepcopy(raw["emulators"])

    if isinstance(raw.get("custom_emulators"), list):
        cfg["custom_emulators"] = [copy.deepcopy(c) for c in raw["custom_emulators"] if isinstance(c, dict)]

    if isinstance(raw.get("steam"), dict):
        cfg["steam"].update(copy.deepcopy(raw["steam"]))
        if not isinstance(cfg["steam"].get("console_collections"), dict):
            cfg["steam"]["console_collections"] = {}
        if not isinstance(cfg["steam"].get("game_collections"), dict):
            cfg["steam"]["game_collections"] = {}
        if not isinstance(cfg["steam"].get("custom_collections"), list):
            cfg["steam"]["custom_collections"] = []
        else:
            cfg["steam"]["custom_collections"] = sorted({
                str(x).strip() for x in cfg["steam"]["custom_collections"] if str(x).strip()
            })
        if not isinstance(cfg["steam"].get("excluded_games"), list):
            cfg["steam"]["excluded_games"] = []
        if not isinstance(cfg["steam"].get("managed_appids"), list):
            cfg["steam"]["managed_appids"] = []
        else:
            cleaned_ids = []
            for x in cfg["steam"]["managed_appids"]:
                try:
                    cleaned_ids.append(int(x) & 0xFFFFFFFF)
                except (TypeError, ValueError):
                    pass
            cfg["steam"]["managed_appids"] = sorted(set(cleaned_ids))
        cfg["steam"].setdefault("include_emulators", True)

    cfg["schema_version"] = 5
    return cfg


def _nas_sgdb_key_file(cfg: dict) -> Optional[Path]:
    shares = cfg.get("shares", [])
    if not shares or not shares[0].get("sync_media"):
        return None
    nas_base = share_emulation_nas_base(shares[0])
    if not nas_base.is_dir():
        return None
    return nas_base / "downloaded_media" / "steamgrid" / ".sgdb_key"


def _write_secret_file(path: Path, value: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".emunas_key_", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(value)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        pass


def get_steamgriddb_api_key(cfg: dict, key_file: Optional[Path] = None, allow_nas: bool = True) -> str:
    """
    Returns SteamGridDB API key, auto-recovering from local backup file,
    shared NAS file (when sync_media is enabled), or STEAMGRIDDB_API_KEY env var.
    """
    steam_cfg = cfg.setdefault("steam", {})
    key = str(steam_cfg.get("api_key") or "").strip()
    if key:
        return key

    target_file = key_file or SGDB_KEY_FILE
    if target_file.is_file():
        try:
            val = target_file.read_text(encoding="utf-8").strip()
            if val:
                steam_cfg["api_key"] = val
                return val
        except OSError:
            pass

    if allow_nas:
        nas_key = _nas_sgdb_key_file(cfg)
        if nas_key is not None and nas_key.is_file():
            try:
                val = nas_key.read_text(encoding="utf-8").strip()
                if val:
                    steam_cfg["api_key"] = val
                    _write_secret_file(target_file, val)
                    return val
            except OSError:
                pass

    env_key = str(os.environ.get("STEAMGRIDDB_API_KEY") or "").strip()
    if env_key:
        steam_cfg["api_key"] = env_key
        return env_key
    return ""


def set_steamgriddb_api_key(
    cfg: dict,
    api_key: str,
    key_file: Optional[Path] = None,
    conf_file: Optional[Path] = None,
    sync_nas: bool = True,
) -> str:
    """Persists SteamGridDB API key into config.json, local 0600 backup, and NAS (when sync_media is enabled)."""
    clean = (api_key or "").strip()
    cfg.setdefault("steam", {})["api_key"] = clean
    save_cfg(cfg, conf_file=conf_file)

    target_file = key_file or SGDB_KEY_FILE
    if clean:
        _write_secret_file(target_file, clean)
        if sync_nas:
            nas_key = _nas_sgdb_key_file(cfg)
            if nas_key is not None:
                _write_secret_file(nas_key, clean)
    else:
        try:
            target_file.unlink(missing_ok=True)
        except OSError:
            pass
        if sync_nas:
            nas_key = _nas_sgdb_key_file(cfg)
            if nas_key is not None:
                try:
                    nas_key.unlink(missing_ok=True)
                except OSError:
                    pass
    return clean


def load_cfg(conf_file: Optional[Path] = None, key_file: Optional[Path] = None) -> dict[str, Any]:
    target = conf_file or CONF_FILE
    bak = target.with_name(f"{target.name}.bak")
    cfg: Optional[dict[str, Any]] = None

    if target.exists():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            cfg = migrate_config(raw)
        except (json.JSONDecodeError, OSError):
            # Keep corrupt copy for diagnostics and attempt recovery from backup
            try:
                corrupt_dst = target.with_name(f"{target.name}.corrupt")
                if target.is_file():
                    os.replace(target, corrupt_dst)
            except OSError:
                pass

    if cfg is None and bak.exists():
        try:
            raw_bak = json.loads(bak.read_text(encoding="utf-8"))
            cfg = migrate_config(raw_bak)
            save_cfg(cfg, conf_file=target)
        except (json.JSONDecodeError, OSError):
            pass

    if cfg is None:
        cfg = default_cfg()

    # Auto-recover SteamGridDB API key from local backup or shared NAS file
    if not str(cfg.get("steam", {}).get("api_key") or "").strip():
        get_steamgriddb_api_key(cfg, key_file=key_file, allow_nas=True)
    return cfg


def save_cfg(cfg: dict[str, Any], conf_file: Optional[Path] = None) -> None:
    target = conf_file or CONF_FILE
    bak = target.with_name(f"{target.name}.bak")
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, indent=2, ensure_ascii=False)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_cfg_", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        if target.is_file():
            try:
                # Only update backup if current config.json is valid JSON
                existing_txt = target.read_text(encoding="utf-8")
                json.loads(existing_txt)
                bak_fd, bak_tmp = tempfile.mkstemp(prefix=".emunas_bak_", dir=str(target.parent))
                with os.fdopen(bak_fd, "w", encoding="utf-8") as bf:
                    bf.write(existing_txt)
                os.replace(bak_tmp, bak)
            except (json.JSONDecodeError, OSError):
                pass
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def new_share(name: str = "Emulation", proto: str = "nfs") -> dict[str, Any]:
    return {
        "id": sanitize_id(name),
        "name": name,
        "protocol": proto,
        "remote": "",
        "subdir": "",
        "sync_saves": False,
        "sync_bios": False,
        "sync_media": False,
        "dolphin_bookmark": True,
        "vers": None,
        "saves_initialized": False,
    }


def share_mountpoint(s: dict) -> Path:
    return MOUNT_BASE / sanitize_id(s["id"])


def share_source_dir(s: dict) -> Path:
    mp = share_mountpoint(s)
    sub = s.get("subdir", "").strip("/")
    return mp / sub if sub else mp


def share_emulation_nas_base(s: dict) -> Path:
    src = share_source_dir(s)
    if src.name.lower() == "roms":
        return src.parent
    return src


def remote_spec(nas_ip: str, s: dict) -> str:
    ip = nas_ip.strip()
    r = s["remote"].strip()
    if s["protocol"] == "nfs":
        return f"{ip}:/{r.lstrip('/')}"
    return f"//{ip}/{r.lstrip('/')}"


def fstype(s: dict) -> str:
    return "nfs" if s["protocol"] == "nfs" else "cifs"


def mount_options(s: dict, vers: Optional[str] = None, probe: bool = False, guest_smb: bool = False) -> str:
    v = vers if vers is not None else s.get("vers")
    if s["protocol"] == "nfs":
        opts = [
            "rw",
            "soft",
            "timeo=80",
            "retrans=2",
            "noatime",
            "rsize=131072",
            "wsize=131072",
        ]
        if probe:
            opts.append("retry=0")
        else:
            opts += ["nofail", "_netdev"]
        if v:
            opts.append(f"vers={v}")
        return ",".join(opts)
    cred = "guest" if guest_smb else f"credentials={CRED_FILE}"
    opts = [cred, f"uid={UID}", f"gid={GID}", "iocharset=utf8", "file_mode=0775", "dir_mode=0775"]
    if not probe:
        opts += ["soft", "nofail", "_netdev"]
    if v:
        opts.append(f"vers={v}")
    return ",".join(opts)


def protocols_in(cfg: dict) -> set[str]:
    return {s["protocol"] for s in cfg.get("shares", [])}


def packages_for(protocols) -> list[str]:
    pk = []
    if "nfs" in protocols:
        pk.append("nfs-utils")
    if "smb" in protocols:
        pk.append("cifs-utils")
    return pk or ["nfs-utils"]
