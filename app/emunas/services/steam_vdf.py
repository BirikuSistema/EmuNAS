"""Pure-Python binary Valve VDF (shortcuts.vdf) parser/serializer, CRC32 AppID, and smart Steam collections."""
import datetime
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any, Optional

from ..config import emulators_dir, save_cfg
from ..models import GameEntry
from ..system import HOME, sanitize_id, sh

TYPE_DICT = 0x00
TYPE_STR = 0x01
TYPE_INT = 0x02
TYPE_END = 0x08


def compute_steam_appid(exe: str, app_name: str) -> int:
    """Computes the exact 32-bit unsigned Steam Grid/Shortcut AppID (CRC32 | 0x80000000)."""
    key = (exe + app_name).encode("utf-8")
    crc = zlib.crc32(key) & 0xFFFFFFFF
    return crc | 0x80000000


def compute_signed_appid(exe: str, app_name: str) -> int:
    """Returns signed 32-bit int representation used inside binary shortcuts.vdf."""
    u = compute_steam_appid(exe, app_name)
    return u - 0x100000000 if u >= 0x80000000 else u


def find_steam_userdata_configs(home_override: Optional[Path] = None) -> list[Path]:
    """Detects Steam user config directories (~/.steam/steam/userdata/<userid>/config)."""
    home = home_override or HOME
    candidates = [
        home / ".steam" / "steam" / "userdata",
        home / ".local" / "share" / "Steam" / "userdata",
    ]
    found: list[Path] = []
    seen: set[str] = set()
    for base in candidates:
        if not base.is_dir():
            continue
        try:
            for e in sorted(os.scandir(base), key=lambda x: x.name):
                if e.is_dir() and e.name.isdigit() and e.name != "0":
                    cfg_dir = Path(e.path) / "config"
                    real = os.path.realpath(str(cfg_dir))
                    if real not in seen:
                        seen.add(real)
                        cfg_dir.mkdir(parents=True, exist_ok=True)
                        found.append(cfg_dir)
        except OSError:
            pass
    return found


def _read_cstring(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.index(b"\x00", pos)
    return buf[pos:end].decode("utf-8", errors="replace"), end + 1


def _parse_dict(buf: bytes, pos: int) -> tuple[dict[str, Any], int]:
    out: dict[str, Any] = {}
    while pos < len(buf):
        t = buf[pos]
        pos += 1
        if t == TYPE_END:
            return out, pos
        key, pos = _read_cstring(buf, pos)
        if t == TYPE_DICT:
            val, pos = _parse_dict(buf, pos)
            out[key] = val
        elif t == TYPE_STR:
            val, pos = _read_cstring(buf, pos)
            out[key] = val
        elif t == TYPE_INT:
            (val,) = struct.unpack_from("<i", buf, pos)
            pos += 4
            out[key] = val
        else:
            raise ValueError(f"Unknown VDF binary type 0x{t:02x} at offset {pos - 1}")
    return out, pos


def parse_shortcuts_vdf(data: bytes) -> list[dict[str, Any]]:
    """Parses binary shortcuts.vdf into a list of shortcut dicts."""
    if not data:
        return []
    root, _ = _parse_dict(data, 0)
    shortcuts_obj = root.get("shortcuts", {})
    if not isinstance(shortcuts_obj, dict):
        return []
    items = []
    for k in sorted(shortcuts_obj.keys(), key=lambda x: int(x) if str(x).isdigit() else 999999):
        v = shortcuts_obj[k]
        if isinstance(v, dict):
            items.append(v)
    return items


def _serialize_dict(d: dict[str, Any]) -> bytes:
    chunks = bytearray()
    for k, v in d.items():
        key_bytes = str(k).encode("utf-8") + b"\x00"
        if isinstance(v, dict):
            chunks.append(TYPE_DICT)
            chunks.extend(key_bytes)
            chunks.extend(_serialize_dict(v))
        elif isinstance(v, bool):
            chunks.append(TYPE_INT)
            chunks.extend(key_bytes)
            chunks.extend(struct.pack("<i", 1 if v else 0))
        elif isinstance(v, int):
            chunks.append(TYPE_INT)
            chunks.extend(key_bytes)
            signed = v - 0x100000000 if v >= 0x80000000 else v
            chunks.extend(struct.pack("<i", signed))
        else:
            chunks.append(TYPE_STR)
            chunks.extend(key_bytes)
            chunks.extend(str(v).encode("utf-8") + b"\x00")
    chunks.append(TYPE_END)
    return bytes(chunks)


def serialize_shortcuts_vdf(shortcuts: list[dict[str, Any]]) -> bytes:
    """Serializes a list of shortcut dicts into Valve binary shortcuts.vdf format."""
    indexed = {str(i): item for i, item in enumerate(shortcuts)}
    return _serialize_dict({"shortcuts": indexed})


def is_steam_running() -> bool:
    return sh(["pgrep", "-x", "steam"], timeout=3).returncode == 0


def is_gaming_mode() -> bool:
    """Detects SteamOS Gaming Mode (gamescope-session) where killing Steam freezes the compositor."""
    if os.environ.get("GAMESCOPE_WAYLAND_DISPLAY", "").strip():
        return True
    for var in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
        if "gamescope" in os.environ.get(var, "").lower():
            return True
    # Only treat active gamescope process as Gaming Mode when not running under a standard desktop WM
    if sh(["pgrep", "-x", "gamescope"], timeout=2).returncode == 0:
        if not any(os.environ.get(v, "").lower() in ("kde", "plasma", "gnome", "xfce", "sway", "hyprland")
                   for v in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP")):
            return True
    return False


def is_launched_from_steam() -> bool:
    """Detects whether EmuNAS itself is running as a child process of Steam."""
    for var in ("SteamAppId", "SteamGameId", "STEAM_ZENITY"):
        if os.environ.get(var, "").strip():
            return True
    # Walk parent chain up to 6 levels checking for steam / reaper
    try:
        pid = os.getppid()
        for _ in range(6):
            if pid <= 1:
                break
            comm_p = Path(f"/proc/{pid}/comm")
            if not comm_p.is_file():
                break
            comm = comm_p.read_text(encoding="utf-8", errors="ignore").strip().lower()
            if comm in ("steam", "reaper"):
                return True
            stat_p = Path(f"/proc/{pid}/stat")
            if not stat_p.is_file():
                break
            txt = stat_p.read_text(encoding="utf-8", errors="ignore")
            rparen = txt.rfind(")")
            if rparen == -1:
                break
            parts = txt[rparen + 2 :].split()
            pid = int(parts[1]) if len(parts) > 1 else 0
    except (OSError, ValueError):
        pass
    return False


def can_safely_restart_steam() -> bool:
    """Returns False in Gaming Mode or when launched inside Steam (killing Steam hangs the session)."""
    return not is_launched_from_steam() and not is_gaming_mode()


def relaunch_steam_silent(log=None) -> bool:
    """Relaunches Steam detached in Desktop Mode so Steam Input trackpads/controls recover immediately."""
    if not shutil.which("steam"):
        return False
    if log:
        log("Restarting Steam...")
    env = dict(os.environ)
    for k in ("PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH"):
        env.pop(k, None)
    try:
        subprocess.Popen(
            ["steam", "-silent"],
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except OSError:
        return False


def close_steam_cleanly(log=None, timeout_sec: int = 10, allow_kill: bool = False) -> bool:
    """
    Attempts a graceful Steam shutdown in Desktop Mode only.
    Never sends pkill by default and never shuts down Steam in Gaming Mode or as a child of Steam.
    """
    if not is_steam_running():
        return True
    if not can_safely_restart_steam():
        return False
    if log:
        log("Closing Steam...")
    sh(["steam", "-shutdown"], timeout=5)
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if not is_steam_running():
            return True
        time.sleep(0.5)
    if allow_kill:
        sh(["pkill", "-TERM", "-x", "steam"], timeout=3)
        time.sleep(1.0)
    return not is_steam_running()


def prepare_steam_for_write(log=None, close_steam: bool = True) -> dict[str, bool]:
    """Determines whether Steam can be closed/restarted safely before modifying VDF/cloudstorage."""
    if not close_steam:
        return {"was_running": False, "closed": True, "restart_required": False, "can_relaunch": False}
    was_running = is_steam_running()
    if not was_running:
        return {"was_running": False, "closed": True, "restart_required": False, "can_relaunch": False}
    if not can_safely_restart_steam():
        return {"was_running": True, "closed": False, "restart_required": True, "can_relaunch": False}
    closed = close_steam_cleanly(log, timeout_sec=10, allow_kill=False)
    return {
        "was_running": True,
        "closed": closed,
        "restart_required": not closed,
        "can_relaunch": closed,
    }


def resolve_game_collection(game: GameEntry, cfg: Optional[dict] = None, use_collections: bool = True) -> str:
    """Resolves the target Steam collection name for a game: game override -> console override -> default."""
    if not use_collections:
        return ""
    if cfg:
        st = cfg.get("steam", {})
        g_cols = st.get("game_collections", {})
        if isinstance(g_cols, dict) and game.id in g_cols:
            val = str(g_cols[game.id] or "").strip()
            return "" if val in ("", "__none__") else val
        c_cols = st.get("console_collections", {})
        if isinstance(c_cols, dict) and game.system in c_cols:
            val = str(c_cols[game.system] or "").strip()
            return "" if val in ("", "__none__") else val
    if game.collection == "__none__":
        return ""
    return (game.collection or game.system or "").strip()


def _format_launch_options(args: list[str]) -> str:
    parts = []
    for a in args:
        s = str(a)
        if not s:
            continue
        if any(ch in s for ch in (" ", "\t", '"', "'", "(", ")", "&", ";", "$", "\\")) or "/" in s:
            parts.append('"' + s.replace('"', '\\"') + '"')
        else:
            parts.append(s)
    return " ".join(parts)


def build_shortcut_entry(
    game: GameEntry,
    use_collections: bool = True,
    collection_name: Optional[str] = None,
) -> dict[str, Any]:
    exe = f'"{game.launch_cmd}"'
    app_name = game.title
    appid = compute_signed_appid(exe, app_name)
    launch_opts = _format_launch_options(game.launch_args)
    if not use_collections:
        tags = {"0": "EmuNAS"}
    else:
        col = collection_name if collection_name is not None else (
            "" if game.collection == "__none__" else (game.collection or game.system)
        )
        tags = {"0": col, "1": "EmuNAS"} if col else {"0": "EmuNAS"}
    return {
        "appid": appid,
        "AppName": app_name,
        "Exe": exe,
        "StartDir": f'"{HOME}"' if game.launch_cmd == "flatpak" else f'"{Path(game.launch_cmd).parent}"',
        "icon": game.icon_path or "",
        "ShortcutPath": "",
        "LaunchOptions": launch_opts,
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "AllowOverlay": 1,
        "OpenVR": 0,
        "Devkit": 0,
        "DevkitGameID": f"emunas:{game.id}",
        "DevkitOverrideAppID": 0,
        "LastPlayTime": 0,
        "FlatpakAppID": "",
        "tags": tags,
    }


def _tokenize_text_vdf(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch in ("{", "}"):
            tokens.append(ch)
            i += 1
            continue
        if ch == '"':
            i += 1
            buf = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            tokens.append("".join(buf))
            continue
        j = i
        while j < n and not text[j].isspace() and text[j] not in ('{', '}', '"'):
            j += 1
        tokens.append(text[i:j])
        i = j
    return tokens


def parse_text_vdf(text: str) -> dict[str, Any]:
    """Parses Valve KeyValues text VDF format into a nested dict."""
    tokens = _tokenize_text_vdf(text)
    idx = 0

    def _read_obj() -> dict[str, Any]:
        nonlocal idx
        obj: dict[str, Any] = {}
        while idx < len(tokens):
            tok = tokens[idx]
            if tok == "}":
                idx += 1
                return obj
            idx += 1
            if idx >= len(tokens):
                break
            nxt = tokens[idx]
            if nxt == "{":
                idx += 1
                obj[tok] = _read_obj()
            else:
                obj[tok] = nxt
                idx += 1
        return obj

    return _read_obj()


def serialize_text_vdf(data: dict[str, Any], indent: int = 0) -> str:
    """Serializes a nested dict into Valve KeyValues text VDF format."""
    lines: list[str] = []
    pad = "\t" * indent
    for k, v in data.items():
        ek = str(k).replace('"', '\\"')
        if isinstance(v, dict):
            lines.append(f'{pad}"{ek}"')
            lines.append(f"{pad}{{")
            body = serialize_text_vdf(v, indent + 1)
            if body:
                lines.append(body.rstrip("\n"))
            lines.append(f"{pad}}}")
        else:
            ev = str(v).replace('"', '\\"')
            lines.append(f'{pad}"{ek}"\t\t"{ev}"')
    return "\n".join(lines) + "\n"


def _resolve_desktop_template_name(steam_base: Path) -> str:
    """Ensures Steam Deck's official desktop_neptune.vdf is available as a template or falls back cleanly."""
    ctrl_base = steam_base / "controller_base"
    desktop_vdf = ctrl_base / "desktop_neptune.vdf"
    tpl_dir = ctrl_base / "templates"
    if desktop_vdf.is_file():
        tpl_dir.mkdir(parents=True, exist_ok=True)
        dst = tpl_dir / "emunas_desktop_neptune.vdf"
        if not dst.is_file():
            shutil.copy2(str(desktop_vdf), str(dst))
        return "emunas_desktop_neptune.vdf"
    if (tpl_dir / "controller_neptune_web_browser.vdf").is_file():
        return "controller_neptune_web_browser.vdf"
    return "controller_neptune_mouse.vdf"


def apply_desktop_steam_input_configs(steam_config_dir: Path, games: list[GameEntry]) -> int:
    """
    Configures Steam Input Desktop/Mouse layout in configset_controller_neptune.vdf
    for emulator app shortcuts (games with desktop_input=True), preserving user configs.
    """
    desktop_games = [g for g in games if g.included and getattr(g, "desktop_input", False)]
    if not desktop_games:
        return 0

    userid = steam_config_dir.parent.name
    steam_base = steam_config_dir.parent.parent.parent
    configset = steam_base / "steamapps" / "common" / "Steam Controller Configs" / userid / "config" / "configset_controller_neptune.vdf"
    if not (steam_base / "controller_base").exists() and not configset.parent.exists():
        return 0

    tpl_name = _resolve_desktop_template_name(steam_base)
    root: dict[str, Any] = {}
    if configset.is_file():
        shutil.copy2(str(configset), str(configset.with_suffix(".vdf.emunas.bak")))
        try:
            root = parse_text_vdf(configset.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            root = {}

    cc = root.setdefault("controller_config", {})
    if not isinstance(cc, dict):
        cc = {}
        root["controller_config"] = cc

    applied = 0
    for g in desktop_games:
        appid_u = compute_steam_appid(f'"{g.launch_cmd}"', g.title)
        for app_key in (str(appid_u), g.title.lower()):
            existing_entry = cc.get(app_key)
            if isinstance(existing_entry, dict) and existing_entry.get("autosave"):
                continue
            cc[app_key] = {"template": tpl_name}
        applied += 1

    configset.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_ctrl_", dir=str(configset.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(serialize_text_vdf(root))
        os.replace(tmp, configset)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return applied


def _vdf_get(entry: dict[str, Any], key: str, default: Any = None) -> Any:
    """Case-insensitive lookup inside a Steam shortcuts.vdf entry dict."""
    if key in entry:
        return entry[key]
    low = key.lower()
    for k, v in entry.items():
        if str(k).lower() == low:
            return v
    return default


def _entry_unsigned_appid(entry: dict[str, Any]) -> Optional[int]:
    raw_id = _vdf_get(entry, "appid")
    if isinstance(raw_id, int):
        return raw_id & 0xFFFFFFFF
    exe = str(_vdf_get(entry, "Exe", "") or "")
    name = str(_vdf_get(entry, "AppName", "") or "")
    if exe and name:
        return compute_steam_appid(exe, name)
    return None


def _norm_exe_name_key(entry: dict[str, Any]) -> tuple[str, str]:
    exe = str(_vdf_get(entry, "Exe", "") or "").strip().strip('"')
    name = str(_vdf_get(entry, "AppName", "") or "").strip()
    return (exe.lower(), name.lower())


def _is_emunas_shortcut(
    entry: dict[str, Any],
    managed_appids: Optional[set[int]] = None,
    managed_keys: Optional[set[tuple[str, str]]] = None,
    emulators_prefix: str = "",
) -> bool:
    """
    Identifies whether a shortcuts.vdf entry belongs to EmuNAS even after Steam
    rewrites tag casing/keys or strips tags during cloud collection sync.
    """
    # 1. Tag check (case-insensitive key and value)
    tags = _vdf_get(entry, "tags", {})
    if isinstance(tags, dict):
        if any(str(v).strip().lower() == "emunas" for v in tags.values()):
            return True

    # 2. Persistent DevkitGameID marker written by EmuNAS
    devkit_id = str(_vdf_get(entry, "DevkitGameID", "") or "")
    if devkit_id.startswith("emunas:"):
        return True

    # 3. Known managed AppID (from previous sync or current sync targets)
    if managed_appids:
        aid = _entry_unsigned_appid(entry)
        if aid is not None and aid in managed_appids:
            return True

    # 4. Exact (Exe, AppName) match against current EmuNAS entries
    if managed_keys:
        ek = _norm_exe_name_key(entry)
        if ek[0] and ek[1] and ek in managed_keys:
            return True

    # 5. Legacy duplicate whose Exe points straight into EmuNAS-managed emulators directory
    if emulators_prefix:
        exe = str(_vdf_get(entry, "Exe", "") or "").strip().strip('"')
        if exe and exe.startswith(emulators_prefix):
            return True

    return False


def _sorted_userdata_configs(home_override: Optional[Path] = None) -> list[Path]:
    """Returns userdata/<id>/config dirs sorted by most recent activity (shortcuts.vdf / cloudstorage mtime)."""
    configs = find_steam_userdata_configs(home_override=home_override)

    def _mtime(cfg_dir: Path) -> float:
        best = 0.0
        for rel in ("shortcuts.vdf", "cloudstorage/cloud-storage-namespace-1.json"):
            p = cfg_dir / rel
            try:
                if p.is_file():
                    best = max(best, p.stat().st_mtime)
            except OSError:
                pass
        return best

    configs.sort(key=_mtime, reverse=True)
    return configs


def get_synced_steam_appids(steam_config_dir: Optional[Path] = None, home_override: Optional[Path] = None) -> set[int]:
    """Returns unsigned 32-bit AppIDs currently present in Steam's shortcuts.vdf (all accounts when dir omitted)."""
    cfg_dirs = [steam_config_dir] if steam_config_dir is not None else _sorted_userdata_configs(home_override=home_override)
    out: set[int] = set()
    for cfg_dir in cfg_dirs:
        vdf_path = cfg_dir / "shortcuts.vdf"
        if not vdf_path.is_file():
            continue
        try:
            entries = parse_shortcuts_vdf(vdf_path.read_bytes())
        except (OSError, ValueError):
            continue
        for e in entries:
            aid = _entry_unsigned_appid(e)
            if aid is not None:
                out.add(aid)
    return out


def _remove_appids_from_cloud_collections(steam_config_dir: Path, remove_appids: set[int]) -> None:
    if not remove_appids:
        return
    cloud_file = steam_config_dir / "cloudstorage" / "cloud-storage-namespace-1.json"
    if not cloud_file.is_file():
        return
    try:
        data = json.loads(cloud_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return
    if not isinstance(data, list):
        return

    ts = int(time.time())
    changed = False
    out: list[Any] = []
    for item in data:
        if not (isinstance(item, list) and len(item) >= 2):
            out.append(item)
            continue
        key, meta = item[0], item[1]
        if isinstance(key, str) and key.startswith("user-collections.") and isinstance(meta, dict) and not meta.get("is_deleted"):
            raw_val = meta.get("value")
            if isinstance(raw_val, str):
                try:
                    val = json.loads(raw_val)
                    if isinstance(val, dict) and "filterSpec" not in val:
                        old_added = [int(x) for x in val.get("added", []) if isinstance(x, int)]
                        new_added = [aid for aid in old_added if aid not in remove_appids]
                        if new_added != old_added:
                            changed = True
                            if key.startswith("user-collections.emunas-") and not new_added:
                                # Drop empty EmuNAS-managed collection cleanly
                                continue
                            val["added"] = new_added
                            try:
                                next_ver = str(int(meta.get("version") or "0") + 1)
                            except (TypeError, ValueError):
                                next_ver = "1"
                            meta = dict(meta)
                            meta["timestamp"] = ts
                            meta["version"] = next_ver
                            meta["value"] = json.dumps(val, ensure_ascii=False)
                            out.append([key, meta])
                            continue
                except json.JSONDecodeError:
                    pass
        out.append(item)

    if changed:
        _atomic_write_bytes_vdf(cloud_file, json.dumps(out, ensure_ascii=False).encode("utf-8"))


def _atomic_write_bytes_vdf(dst: Path, payload: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_vdf_", dir=str(dst.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
        os.replace(tmp, dst)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _remove_controller_entries(steam_config_dir: Path, remove_appids: set[int]) -> None:
    if not remove_appids:
        return
    userid = steam_config_dir.parent.name
    steam_base = steam_config_dir.parent.parent.parent
    configset = steam_base / "steamapps" / "common" / "Steam Controller Configs" / userid / "config" / "configset_controller_neptune.vdf"
    if not configset.is_file():
        return
    try:
        root = parse_text_vdf(configset.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return
    cc = root.get("controller_config")
    if not isinstance(cc, dict):
        return
    changed = False
    for aid in remove_appids:
        k = str(aid)
        if k in cc:
            cc.pop(k, None)
            changed = True
    if changed:
        _atomic_write_bytes_vdf(configset, serialize_text_vdf(root).encode("utf-8"))


def list_steam_collections(steam_config_dir: Optional[Path] = None, home_override: Optional[Path] = None) -> list[dict[str, Any]]:
    """Reads static user collections from Steam's cloud-storage-namespace-1.json (and shortcuts.vdf tags)."""
    cfg_dirs = [steam_config_dir] if steam_config_dir is not None else _sorted_userdata_configs(home_override=home_override)
    if not cfg_dirs:
        return []

    by_name_lower: dict[str, dict[str, Any]] = {}
    for cfg_dir in cfg_dirs:
        cloud_file = cfg_dir / "cloudstorage" / "cloud-storage-namespace-1.json"
        if cloud_file.is_file():
            try:
                data = json.loads(cloud_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = []
            if isinstance(data, list):
                for item in data:
                    if not (isinstance(item, list) and len(item) >= 2):
                        continue
                    key, meta = item[0], item[1]
                    if not (isinstance(key, str) and key.startswith("user-collections.") and isinstance(meta, dict)):
                        continue
                    if meta.get("is_deleted"):
                        continue
                    raw_val = meta.get("value")
                    if not isinstance(raw_val, str):
                        continue
                    try:
                        val = json.loads(raw_val)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(val, dict) or "filterSpec" in val:
                        continue
                    name = str(val.get("name") or "").strip()
                    if not name:
                        continue
                    added = [int(x) for x in val.get("added", []) if isinstance(x, int)]
                    low = name.lower()
                    if low in by_name_lower:
                        existing = by_name_lower[low]
                        for aid in added:
                            if aid not in existing["added"]:
                                existing["added"].append(aid)
                    else:
                        by_name_lower[low] = {
                            "id": str(val.get("id") or key.split(".", 1)[1]),
                            "key": key,
                            "name": name,
                            "added": added,
                            "is_emunas": key.startswith("user-collections.emunas-"),
                        }

        # When aggregating across all accounts (UI selector), also pick up static tags from shortcuts.vdf
        if steam_config_dir is None:
            vdf_path = cfg_dir / "shortcuts.vdf"
            if vdf_path.is_file():
                try:
                    entries = parse_shortcuts_vdf(vdf_path.read_bytes())
                except (OSError, ValueError):
                    entries = []
                for e in entries:
                    tags = _vdf_get(e, "tags", {})
                    if not isinstance(tags, dict):
                        continue
                    aid = _entry_unsigned_appid(e)
                    for tv in tags.values():
                        tname = str(tv or "").strip()
                        if not tname or tname.lower() == "emunas":
                            continue
                        low = tname.lower()
                        if low in by_name_lower:
                            if aid is not None and aid not in by_name_lower[low]["added"]:
                                by_name_lower[low]["added"].append(aid)
                        else:
                            by_name_lower[low] = {
                                "id": f"tag-{sanitize_id(low)}",
                                "key": f"tag.{sanitize_id(low)}",
                                "name": tname,
                                "added": [aid] if aid is not None else [],
                                "is_emunas": False,
                            }

    collections = list(by_name_lower.values())
    collections.sort(key=lambda c: c["name"].lower())
    return collections


def _update_steam_cloud_collections(
    steam_config_dir: Path,
    games: list[GameEntry],
    cfg: Optional[dict] = None,
    all_managed_appids: Optional[set[int]] = None,
    use_collections: bool = True,
) -> None:
    """Non-destructively updates SteamOS cloud-storage-namespace-1.json preserving user's Steam games."""
    cloud_file = steam_config_dir / "cloudstorage" / "cloud-storage-namespace-1.json"
    cloud_file.parent.mkdir(parents=True, exist_ok=True)
    data: list[Any] = []
    if cloud_file.is_file():
        try:
            loaded = json.loads(cloud_file.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                data = loaded
        except (json.JSONDecodeError, OSError):
            data = []

    emunas_appids: set[int] = set(all_managed_appids or set())
    by_col_lower: dict[str, tuple[str, list[int]]] = {}

    for g in games:
        appid_u = compute_steam_appid(f'"{g.launch_cmd}"', g.title)
        emunas_appids.add(appid_u)
        if not g.included or not use_collections:
            continue
        col_name = resolve_game_collection(g, cfg, use_collections=use_collections)
        if not col_name:
            continue
        low = col_name.lower()
        if low not in by_col_lower:
            by_col_lower[low] = (col_name, [])
        if appid_u not in by_col_lower[low][1]:
            by_col_lower[low][1].append(appid_u)

    ts = int(time.time())
    filtered: list[Any] = []

    for item in data:
        if not (isinstance(item, list) and len(item) >= 2):
            filtered.append(item)
            continue
        key, meta = item[0], item[1]
        if isinstance(key, str) and key.startswith("user-collections.emunas-"):
            # Re-written below cleanly; also record its old added appids as EmuNAS-managed
            if isinstance(meta, dict) and isinstance(meta.get("value"), str):
                try:
                    old_v = json.loads(meta["value"])
                    for aid in old_v.get("added", []):
                        if isinstance(aid, int):
                            emunas_appids.add(aid)
                except json.JSONDecodeError:
                    pass
            continue

        if isinstance(key, str) and key.startswith("user-collections.") and isinstance(meta, dict) and not meta.get("is_deleted"):
            raw_val = meta.get("value")
            if isinstance(raw_val, str):
                try:
                    val = json.loads(raw_val)
                    if isinstance(val, dict) and "filterSpec" not in val and val.get("name"):
                        old_added = [int(x) for x in val.get("added", []) if isinstance(x, int)]
                        base_added = [aid for aid in old_added if aid not in emunas_appids]
                        name_low = str(val["name"]).strip().lower()
                        target_tuple = by_col_lower.pop(name_low, None)
                        new_added = list(base_added)
                        if target_tuple is not None:
                            for aid in target_tuple[1]:
                                if aid not in new_added:
                                    new_added.append(aid)
                        if new_added != old_added:
                            val["added"] = new_added
                            try:
                                next_ver = str(int(meta.get("version") or "0") + 1)
                            except (TypeError, ValueError):
                                next_ver = "1"
                            meta = dict(meta)
                            meta["timestamp"] = ts
                            meta["version"] = next_ver
                            meta["value"] = json.dumps(val, ensure_ascii=False)
                            filtered.append([key, meta])
                            continue
                except json.JSONDecodeError:
                    pass
        filtered.append(item)

    for _low, (display_name, appids) in sorted(by_col_lower.items()):
        if not appids:
            continue
        col_id = f"emunas-{sanitize_id(display_name.lower())}"
        key = f"user-collections.{col_id}"
        val_obj = {
            "id": col_id,
            "name": display_name,
            "added": appids,
            "removed": [],
        }
        filtered.append([key, {"key": key, "timestamp": ts, "value": json.dumps(val_obj, ensure_ascii=False), "version": "1"}])

    cloud_file.write_text(json.dumps(filtered, ensure_ascii=False), encoding="utf-8")


def _copy_artwork_incremental(src: Path, dst: Path) -> bool:
    """Copies artwork only if missing or changed; unlinks symlinks to avoid SameFileError."""
    if not src.is_file():
        return False
    try:
        if dst.is_symlink():
            if os.path.realpath(str(dst)) == os.path.realpath(str(src)):
                return False
            dst.unlink(missing_ok=True)
        elif dst.is_file():
            if os.path.abspath(str(src)) == os.path.abspath(str(dst)):
                return False
            st_s = src.stat()
            st_d = dst.stat()
            if st_s.st_size == st_d.st_size and abs(st_s.st_mtime - st_d.st_mtime) <= 2.0:
                return False
        shutil.copy2(str(src), str(dst))
        return True
    except (shutil.SameFileError, OSError):
        return False


def sync_games_to_steam(
    log,
    games: list[GameEntry],
    steam_config_dir: Path,
    close_steam: bool = True,
    use_collections: bool = True,
    cfg: Optional[dict] = None,
    relaunch_steam: bool = True,
) -> dict[str, Any]:
    """
    Merges EmuNAS games into shortcuts.vdf (preserving user's non-EmuNAS shortcuts),
    creates shortcuts.vdf.emunas.bak, copies cached artwork incrementally into config/grid/,
    and updates SteamOS Gaming Mode static/existing collections non-destructively.
    """
    state = prepare_steam_for_write(log, close_steam=close_steam)

    steam_config_dir.mkdir(parents=True, exist_ok=True)
    vdf_path = steam_config_dir / "shortcuts.vdf"
    existing: list[dict[str, Any]] = []
    if vdf_path.is_file():
        bak_path = steam_config_dir / "shortcuts.vdf.emunas.bak"
        shutil.copy2(str(vdf_path), str(bak_path))
        existing = parse_shortcuts_vdf(vdf_path.read_bytes())

    managed_appids_cfg = {
        int(x) & 0xFFFFFFFF for x in (cfg.get("steam", {}).get("managed_appids", []) if cfg else [])
        if isinstance(x, int)
    }

    managed: list[dict[str, Any]] = []
    new_managed_appids: set[int] = set()
    new_managed_keys: set[tuple[str, str]] = set()
    seen_managed_ids: set[int] = set()
    for g in games:
        if not g.included:
            continue
        col_name = resolve_game_collection(g, cfg, use_collections=use_collections)
        entry_dict = build_shortcut_entry(g, use_collections=use_collections, collection_name=col_name)
        aid_u = int(entry_dict["appid"]) & 0xFFFFFFFF
        if aid_u in seen_managed_ids:
            continue
        seen_managed_ids.add(aid_u)
        managed.append(entry_dict)
        new_managed_appids.add(aid_u)
        new_managed_keys.add(_norm_exe_name_key(entry_dict))

    # Also treat all scanned game appids/keys (including excluded ones) as EmuNAS-owned so toggling off removes them
    all_target_appids: set[int] = set(new_managed_appids) | set(managed_appids_cfg)
    all_target_keys: set[tuple[str, str]] = set(new_managed_keys)
    for g in games:
        exe = f'"{g.launch_cmd}"'
        all_target_appids.add(compute_steam_appid(exe, g.title))
        all_target_keys.add((g.launch_cmd.strip().lower(), g.title.strip().lower()))

    emu_prefix = ""
    if cfg is not None:
        try:
            emu_dir_str = str(emulators_dir(cfg)).rstrip("/")
            if emu_dir_str:
                emu_prefix = emu_dir_str + "/"
        except Exception:
            emu_prefix = ""

    old_emunas_appids = {
        aid for e in existing
        if _is_emunas_shortcut(e, all_target_appids, all_target_keys, emu_prefix)
        and (aid := _entry_unsigned_appid(e)) is not None
    }
    preserved = [
        e for e in existing
        if not _is_emunas_shortcut(e, all_target_appids, all_target_keys, emu_prefix)
    ]

    # Deduplicate any accidental exact duplicates inside preserved entries? No, keep user's untouched.
    merged = preserved + managed
    payload = serialize_shortcuts_vdf(merged)
    _atomic_write_bytes_vdf(vdf_path, payload)

    if use_collections or (steam_config_dir / "cloudstorage" / "cloud-storage-namespace-1.json").is_file():
        _update_steam_cloud_collections(
            steam_config_dir,
            games,
            cfg=cfg,
            all_managed_appids=old_emunas_appids | all_target_appids,
            use_collections=use_collections,
        )

    desktop_applied = apply_desktop_steam_input_configs(steam_config_dir, games)

    grid_dir = steam_config_dir / "grid"
    grid_dir.mkdir(parents=True, exist_ok=True)
    art_copied = 0
    for g in games:
        if not g.included:
            continue
        exe = f'"{g.launch_cmd}"'
        appid_u = compute_steam_appid(exe, g.title)
        g.steam_appid = appid_u
        mapping = [
            (g.grid_p, f"{appid_u}p.png"),
            (g.grid_h, f"{appid_u}.png"),
            (g.hero, f"{appid_u}_hero.png"),
            (g.logo, f"{appid_u}_logo.png"),
        ]
        for src_str, dst_name in mapping:
            if src_str and _copy_artwork_incremental(Path(src_str), grid_dir / dst_name):
                art_copied += 1

    if cfg is not None:
        st_cfg = cfg.setdefault("steam", {})
        st_cfg["managed_appids"] = sorted(new_managed_appids)
        st_cfg["last_sync"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_cfg(cfg)

    restarted_steam = False
    if relaunch_steam and state["can_relaunch"] and state["was_running"]:
        restarted_steam = relaunch_steam_silent(log)

    return {
        "synced": len(managed),
        "preserved": len(preserved),
        "removed_old": len(existing) - len(preserved),
        "artwork_files": art_copied,
        "desktop_input_apps": desktop_applied,
        "vdf_path": str(vdf_path),
        "restart_required": state["restart_required"],
        "restarted_steam": restarted_steam,
    }


def remove_games_from_steam(
    log,
    target_appids: set[int],
    steam_config_dir: Path,
    close_steam: bool = True,
    cfg: Optional[dict] = None,
    remove_all_emunas: bool = False,
    relaunch_steam: bool = True,
) -> dict[str, Any]:
    """
    Removes specific AppIDs (or all EmuNAS shortcuts) from shortcuts.vdf,
    static cloud collections, Steam Controller configs, and config/grid/.
    """
    state = prepare_steam_for_write(log, close_steam=close_steam)

    vdf_path = steam_config_dir / "shortcuts.vdf"
    target_unsigned = {int(a) & 0xFFFFFFFF for a in target_appids}
    managed_cfg = {
        int(x) & 0xFFFFFFFF for x in (cfg.get("steam", {}).get("managed_appids", []) if cfg else [])
        if isinstance(x, int)
    }

    existing: list[dict[str, Any]] = []
    if vdf_path.is_file():
        bak_path = steam_config_dir / "shortcuts.vdf.emunas.bak"
        shutil.copy2(str(vdf_path), str(bak_path))
        existing = parse_shortcuts_vdf(vdf_path.read_bytes())

    emu_prefix = ""
    if cfg is not None:
        try:
            emu_dir_str = str(emulators_dir(cfg)).rstrip("/")
            if emu_dir_str:
                emu_prefix = emu_dir_str + "/"
        except Exception:
            emu_prefix = ""

    kept: list[dict[str, Any]] = []
    removed_ids: set[int] = set(target_unsigned)
    removed_count = 0

    for entry in existing:
        aid = _entry_unsigned_appid(entry)
        should_remove = False
        if remove_all_emunas:
            should_remove = _is_emunas_shortcut(entry, managed_cfg, None, emu_prefix)
        elif aid is not None and aid in target_unsigned:
            should_remove = True
        if should_remove:
            removed_count += 1
            if aid is not None:
                removed_ids.add(aid)
        else:
            kept.append(entry)

    if existing:
        _atomic_write_bytes_vdf(vdf_path, serialize_shortcuts_vdf(kept))

    _remove_appids_from_cloud_collections(steam_config_dir, removed_ids)
    _remove_controller_entries(steam_config_dir, removed_ids)

    grid_dir = steam_config_dir / "grid"
    art_removed = 0
    if grid_dir.is_dir():
        for aid in removed_ids:
            for suffix in ("p.png", ".png", "_hero.png", "_logo.png"):
                p = grid_dir / f"{aid}{suffix}"
                if p.is_file():
                    try:
                        p.unlink()
                        art_removed += 1
                    except OSError:
                        pass

    if cfg is not None:
        st_cfg = cfg.setdefault("steam", {})
        cur_managed = {
            int(x) & 0xFFFFFFFF for x in st_cfg.get("managed_appids", []) if isinstance(x, int)
        }
        st_cfg["managed_appids"] = [] if remove_all_emunas else sorted(cur_managed - removed_ids)
        save_cfg(cfg)

    restarted_steam = False
    if relaunch_steam and state["can_relaunch"] and state["was_running"]:
        restarted_steam = relaunch_steam_silent(log)

    return {
        "removed": removed_count,
        "artwork_removed": art_removed,
        "remaining": len(kept),
        "restart_required": state["restart_required"],
        "restarted_steam": restarted_steam,
    }
