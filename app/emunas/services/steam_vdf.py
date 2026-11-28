"""Pure-Python binary Valve VDF (shortcuts.vdf) parser/serializer, CRC32 AppID, and smart Steam collections."""
import json
import os
import shutil
import struct
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any, Optional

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


def close_steam_cleanly(log=None, timeout_sec: int = 12) -> bool:
    if not is_steam_running():
        return True
    if log:
        log("Closing Steam...")
    sh(["steam", "-shutdown"], timeout=5)
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if not is_steam_running():
            return True
        time.sleep(0.5)
    sh(["pkill", "-TERM", "-x", "steam"], timeout=3)
    time.sleep(1.0)
    return not is_steam_running()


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
        "DevkitGameID": "",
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


def _is_emunas_shortcut(entry: dict[str, Any]) -> bool:
    tags = entry.get("tags", {})
    if isinstance(tags, dict):
        return "EmuNAS" in tags.values()
    return False


def list_steam_collections(steam_config_dir: Optional[Path] = None, home_override: Optional[Path] = None) -> list[dict[str, Any]]:
    """Reads static user collections from Steam's cloud-storage-namespace-1.json."""
    cfg_dir = steam_config_dir
    if cfg_dir is None:
        configs = find_steam_userdata_configs(home_override=home_override)
        if not configs:
            return []
        cfg_dir = configs[0]

    cloud_file = cfg_dir / "cloudstorage" / "cloud-storage-namespace-1.json"
    if not cloud_file.is_file():
        return []
    try:
        data = json.loads(cloud_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(data, list):
        return []

    collections: list[dict[str, Any]] = []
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
        collections.append({
            "id": str(val.get("id") or key.split(".", 1)[1]),
            "key": key,
            "name": name,
            "added": added,
            "is_emunas": key.startswith("user-collections.emunas-"),
        })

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


def sync_games_to_steam(
    log,
    games: list[GameEntry],
    steam_config_dir: Path,
    close_steam: bool = True,
    use_collections: bool = True,
    cfg: Optional[dict] = None,
) -> dict[str, Any]:
    """
    Merges EmuNAS games into shortcuts.vdf (preserving user's non-EmuNAS shortcuts),
    creates shortcuts.vdf.emunas.bak, copies cached artwork into config/grid/,
    and updates SteamOS Gaming Mode static/existing collections non-destructively.
    """
    if close_steam:
        close_steam_cleanly(log)

    steam_config_dir.mkdir(parents=True, exist_ok=True)
    vdf_path = steam_config_dir / "shortcuts.vdf"
    existing: list[dict[str, Any]] = []
    if vdf_path.is_file():
        bak_path = steam_config_dir / "shortcuts.vdf.emunas.bak"
        shutil.copy2(str(vdf_path), str(bak_path))
        existing = parse_shortcuts_vdf(vdf_path.read_bytes())

    old_emunas_appids = {
        int(e["appid"]) & 0xFFFFFFFF
        for e in existing
        if _is_emunas_shortcut(e) and isinstance(e.get("appid"), int)
    }
    preserved = [e for e in existing if not _is_emunas_shortcut(e)]

    managed = []
    for g in games:
        if not g.included:
            continue
        col_name = resolve_game_collection(g, cfg, use_collections=use_collections)
        managed.append(build_shortcut_entry(g, use_collections=use_collections, collection_name=col_name))
    merged = preserved + managed

    payload = serialize_shortcuts_vdf(merged)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_vdf_", dir=str(steam_config_dir))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
        os.replace(tmp, vdf_path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

    if use_collections or (steam_config_dir / "cloudstorage" / "cloud-storage-namespace-1.json").is_file():
        _update_steam_cloud_collections(
            steam_config_dir,
            games,
            cfg=cfg,
            all_managed_appids=old_emunas_appids,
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
            if src_str and Path(src_str).is_file():
                shutil.copy2(src_str, str(grid_dir / dst_name))
                art_copied += 1

    return {
        "synced": len(managed),
        "preserved": len(preserved),
        "artwork_files": art_copied,
        "desktop_input_apps": desktop_applied,
        "vdf_path": str(vdf_path),
    }
