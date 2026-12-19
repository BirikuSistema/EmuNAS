"""Game scanner (recursive up to 3 levels, .nup/multi-track/DLC filtering) and SteamGridDB artwork client."""
import datetime
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from .. import APP_TITLE, VERSION
from ..config import (
    STEAM_LIBRARY_CACHE_FILE,
    SYSTEM_NAMES,
    detect_roms_path,
    downloaded_media_dir,
    emulators_dir,
    storage_dir,
)
from ..emulators import get_all_emulators
from ..models import GameEntry
from ..system import sanitize_id, write_log
from .emulator_manager import get_emulator_executable, is_emulator_installed
from .steam_vdf import compute_steam_appid, resolve_game_collection

EMULATOR_APP_SYSTEM = "Emuladores"

IGNORED_SUBDIRS = {"updates", "update", "dlc", "dlcs", "addons", "patches", "bios", "saves"}


def _clean_title(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", stem)
    return re.sub(r"\s+", " ", stem).strip() or Path(filename).stem


def _collect_rom_files(root: Path, exts: set[str], max_depth: int = 3) -> list[Path]:
    found: list[Path] = []

    def _walk(cur: Path, depth: int):
        if depth > max_depth:
            return
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name.lower())
        except OSError:
            return
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_file(follow_symlinks=True):
                if Path(entry.name).suffix.lower() in exts:
                    found.append(Path(entry.path))
            elif entry.is_dir(follow_symlinks=True) and entry.name.lower() not in IGNORED_SUBDIRS:
                _walk(Path(entry.path), depth + 1)

    _walk(root, 1)
    return found


def _artwork_cache_dir(cfg: dict, sys_key: str, title: str) -> Path:
    return downloaded_media_dir(cfg) / "steamgrid" / sanitize_id(sys_key.lower()) / sanitize_id(title)


def save_cached_games(games: list[GameEntry], cache_file: Optional[Path] = None, last_scan: str = "") -> str:
    """Persists scanned GameEntry list locally so Steam Library remembers state between restarts."""
    target = cache_file or STEAM_LIBRARY_CACHE_FILE
    stamp = last_scan or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload = {
        "last_scan": stamp,
        "games": [asdict(g) for g in games],
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".emunas_lib_", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            os.replace(tmp, target)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        pass
    return stamp


def load_cached_games(cfg: dict, cache_file: Optional[Path] = None) -> tuple[list[GameEntry], str]:
    """Loads previously scanned games from cache and refreshes inclusion/collection/artwork paths."""
    target = cache_file or STEAM_LIBRARY_CACHE_FILE
    if not target.is_file():
        return [], ""
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return [], ""
    if not isinstance(data, dict) or not isinstance(data.get("games"), list):
        return [], ""

    excluded = set(cfg.get("steam", {}).get("excluded_games", []))
    use_collections = bool(cfg.get("steam", {}).get("use_collections", True))
    include_emus = bool(cfg.get("steam", {}).get("include_emulators", True))
    known_fields = set(GameEntry.__dataclass_fields__.keys())

    games: list[GameEntry] = []
    seen_ids: set[str] = set()
    for raw in data["games"]:
        if not isinstance(raw, dict):
            continue
        filtered = {k: v for k, v in raw.items() if k in known_fields}
        if not filtered.get("id") or not filtered.get("title") or not filtered.get("launch_cmd"):
            continue
        gid = str(filtered["id"])
        if gid in seen_ids:
            continue
        if gid.startswith("emulator:") and not include_emus:
            continue
        seen_ids.add(gid)
        g = GameEntry(**filtered)
        g.included = gid not in excluded
        g.collection = resolve_game_collection(g, cfg, use_collections=use_collections)
        g.steam_appid = compute_steam_appid(f'"{g.launch_cmd}"', g.title)
        # Re-check local artwork existence cleanly
        for attr in ("icon_path", "grid_p", "grid_h", "hero", "logo"):
            p_str = getattr(g, attr, "")
            if p_str and not Path(p_str).is_file():
                setattr(g, attr, "")
        games.append(g)

    return games, str(data.get("last_scan") or "")


def _build_rom_launch_parts(plugin, installed_mode: str, exe: Optional[Path], default_launch_cmd: str, rom: Path, custom_args: Optional[str]) -> list[str]:
    if installed_mode == "flatpak" and plugin.flatpak_id:
        base_parts = plugin.launch_command(Path("flatpak"), rom, template_override=custom_args)
        return ["flatpak", "run", plugin.flatpak_id, *base_parts[1:]]
    cmd_target = Path(str(exe) if exe else default_launch_cmd)
    return plugin.launch_command(cmd_target, rom, template_override=custom_args)


def scan_games(cfg: dict) -> list[GameEntry]:
    """Scans ROMs and installed PS3/PS4 games across built-in and custom emulators."""
    roms_root = Path(cfg.get("roms_path") or detect_roms_path()).expanduser()
    excluded = set(cfg.get("steam", {}).get("excluded_games", []))
    use_collections = bool(cfg.get("steam", {}).get("use_collections", True))
    games: list[GameEntry] = []
    seen_ids: set[str] = set()

    for plugin in get_all_emulators(cfg):
        installed, mode = is_emulator_installed(plugin, cfg)
        exe = get_emulator_executable(plugin, cfg)
        launch_cmd = str(exe) if exe else str(emulators_dir(cfg) / plugin.appimage_filename)
        custom_args = (cfg.get("emulators", {}).get(plugin.id, {}).get("custom_launch_args") or "").strip() or None
        exts = {e.lower() for e in plugin.rom_extensions}

        for sys_id in plugin.systems:
            sys_dir = roms_root / sys_id
            if not sys_dir.is_dir():
                continue
            sys_label = SYSTEM_NAMES.get(sys_id, sys_id.upper())
            candidates = _collect_rom_files(sys_dir, exts, max_depth=3)

            cue_dirs = {p.parent for p in candidates if p.suffix.lower() == ".cue"}
            for rom in candidates:
                if rom.suffix.lower() == ".bin" and rom.parent in cue_dirs:
                    continue
                title = _clean_title(rom.name)
                gid = f"{sys_id}:{sanitize_id(rom.name)}"
                if gid in seen_ids:
                    continue
                seen_ids.add(gid)

                cache_dir = _artwork_cache_dir(cfg, sys_label, title)
                legacy_dir = _artwork_cache_dir(cfg, sys_id, title)
                art_dir = cache_dir if (cache_dir / "grid_p.png").is_file() else legacy_dir

                cmd_parts = _build_rom_launch_parts(plugin, mode, exe, launch_cmd, rom, custom_args)
                appid_u = compute_steam_appid(f'"{cmd_parts[0]}"', title)
                entry = GameEntry(
                    id=gid,
                    title=title,
                    system=sys_label,
                    emulator_id=plugin.id,
                    rom_path=str(rom),
                    launch_cmd=cmd_parts[0],
                    launch_args=cmd_parts[1:],
                    included=gid not in excluded,
                    icon_path=str(art_dir / "icon.png") if (art_dir / "icon.png").is_file() else "",
                    grid_p=str(art_dir / "grid_p.png") if (art_dir / "grid_p.png").is_file() else "",
                    grid_h=str(art_dir / "grid_h.png") if (art_dir / "grid_h.png").is_file() else "",
                    hero=str(art_dir / "hero.png") if (art_dir / "hero.png").is_file() else "",
                    logo=str(art_dir / "logo.png") if (art_dir / "logo.png").is_file() else "",
                    steam_appid=appid_u,
                )
                entry.collection = resolve_game_collection(entry, cfg, use_collections=use_collections)
                games.append(entry)

        if plugin.id in ("rpcs3", "shadps4"):
            st_sub = storage_dir(cfg) / plugin.id / plugin.heavy_storage_name
            if plugin.id == "rpcs3":
                st_sub = st_sub / "game"
            if st_sub.is_dir():
                try:
                    for entry in sorted(os.scandir(st_sub), key=lambda e: e.name.lower()):
                        if not entry.is_dir() or entry.name.startswith("."):
                            continue
                        gid = f"{plugin.id}:{entry.name}"
                        if gid in seen_ids:
                            continue
                        seen_ids.add(gid)
                        sys_label = SYSTEM_NAMES.get(plugin.systems[0], plugin.systems[0].upper())
                        art_dir = _artwork_cache_dir(cfg, sys_label, entry.name)
                        target_p = Path(entry.path)
                        if plugin.id == "rpcs3" and (target_p / "USRDIR" / "EBOOT.BIN").is_file():
                            target_p = target_p / "USRDIR" / "EBOOT.BIN"
                        elif plugin.id == "shadps4" and (target_p / "eboot.bin").is_file():
                            target_p = target_p / "eboot.bin"
                        cmd_parts = _build_rom_launch_parts(plugin, mode, exe, launch_cmd, target_p, custom_args)
                        appid_u = compute_steam_appid(f'"{cmd_parts[0]}"', entry.name)
                        entry_obj = GameEntry(
                            id=gid,
                            title=entry.name,
                            system=sys_label,
                            emulator_id=plugin.id,
                            rom_path=str(target_p),
                            launch_cmd=cmd_parts[0],
                            launch_args=cmd_parts[1:],
                            included=gid not in excluded,
                            icon_path=str(art_dir / "icon.png") if (art_dir / "icon.png").is_file() else "",
                            grid_p=str(art_dir / "grid_p.png") if (art_dir / "grid_p.png").is_file() else "",
                            grid_h=str(art_dir / "grid_h.png") if (art_dir / "grid_h.png").is_file() else "",
                            hero=str(art_dir / "hero.png") if (art_dir / "hero.png").is_file() else "",
                            logo=str(art_dir / "logo.png") if (art_dir / "logo.png").is_file() else "",
                            steam_appid=appid_u,
                        )
                        entry_obj.collection = resolve_game_collection(entry_obj, cfg, use_collections=use_collections)
                        games.append(entry_obj)
                except OSError:
                    pass

        if cfg.get("steam", {}).get("include_emulators", True) and installed:
            app_title = plugin.name.split(" (", 1)[0].strip() or plugin.name
            gid = f"emulator:{plugin.id}"
            if gid not in seen_ids:
                seen_ids.add(gid)
                if mode == "flatpak" and plugin.flatpak_id:
                    emu_cmd = "flatpak"
                    emu_args = ["run", plugin.flatpak_id]
                else:
                    emu_cmd = str(exe) if exe else launch_cmd
                    emu_args = []
                art_dir = _artwork_cache_dir(cfg, EMULATOR_APP_SYSTEM, app_title)
                appid_u = compute_steam_appid(f'"{emu_cmd}"', app_title)
                emu_entry = GameEntry(
                    id=gid,
                    title=app_title,
                    system=EMULATOR_APP_SYSTEM,
                    emulator_id=plugin.id,
                    rom_path=emu_cmd,
                    launch_cmd=emu_cmd,
                    launch_args=emu_args,
                    included=gid not in excluded,
                    desktop_input=True,
                    icon_path=str(art_dir / "icon.png") if (art_dir / "icon.png").is_file() else "",
                    grid_p=str(art_dir / "grid_p.png") if (art_dir / "grid_p.png").is_file() else "",
                    grid_h=str(art_dir / "grid_h.png") if (art_dir / "grid_h.png").is_file() else "",
                    hero=str(art_dir / "hero.png") if (art_dir / "hero.png").is_file() else "",
                    logo=str(art_dir / "logo.png") if (art_dir / "logo.png").is_file() else "",
                    steam_appid=appid_u,
                )
                emu_entry.collection = resolve_game_collection(emu_entry, cfg, use_collections=use_collections)
                games.append(emu_entry)

    return games


def _sgdb_get(endpoint: str, api_key: str, timeout: float = 8.0) -> dict:
    url = f"https://www.steamgriddb.com/api/v2{endpoint}"
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": f"{APP_TITLE}/{VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dst: Path, timeout: float = 15.0) -> bool:
    if dst.is_file():
        return True
    dst.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_TITLE}/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        dst.write_bytes(resp.read())
    return True


def fetch_artwork_for_game(game: GameEntry, api_key: str, cfg: dict) -> bool:
    """Downloads SteamGridDB grid/hero/logo/icon into downloaded_media/steamgrid/ (cached on NAS)."""
    if not api_key.strip():
        raise RuntimeError("Missing SteamGridDB API Key.")
    cache_dir = _artwork_cache_dir(cfg, game.system, game.title)
    if (cache_dir / "grid_p.png").is_file():
        game.grid_p = str(cache_dir / "grid_p.png")
        game.grid_h = str(cache_dir / "grid_h.png") if (cache_dir / "grid_h.png").is_file() else game.grid_h
        game.hero = str(cache_dir / "hero.png") if (cache_dir / "hero.png").is_file() else game.hero
        game.logo = str(cache_dir / "logo.png") if (cache_dir / "logo.png").is_file() else game.logo
        game.icon_path = str(cache_dir / "icon.png") if (cache_dir / "icon.png").is_file() else game.icon_path
        return True

    q = urllib.parse.quote(game.title)
    try:
        res = _sgdb_get(f"/search/autocomplete/{q}", api_key)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError(f"SteamGridDB API Key inválida o rechazada (HTTP {e.code}).") from e
        write_log(f"SteamGridDB search error ({game.title}): HTTP {e.code}")
        return False
    except Exception as e:
        write_log(f"SteamGridDB search warning ({game.title}): {e}")
        return False

    items = res.get("data") or []
    if not items:
        return False
    sgdb_id = items[0]["id"]

    endpoints = [
        (f"/grids/game/{sgdb_id}?dimensions=600x900", "grid_p.png", "grid_p"),
        (f"/grids/game/{sgdb_id}?dimensions=920x430", "grid_h.png", "grid_h"),
        (f"/heroes/game/{sgdb_id}", "hero.png", "hero"),
        (f"/logos/game/{sgdb_id}", "logo.png", "logo"),
        (f"/icons/game/{sgdb_id}", "icon.png", "icon_path"),
    ]
    fetched_any = False
    for ep, fname, attr in endpoints:
        try:
            d = _sgdb_get(ep, api_key)
            arr = d.get("data") or []
            if arr and arr[0].get("url"):
                out_p = cache_dir / fname
                _download_file(arr[0]["url"], out_p)
                setattr(game, attr, str(out_p))
                fetched_any = True
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise RuntimeError(f"SteamGridDB API Key inválida o rechazada (HTTP {e.code}).") from e
            write_log(f"SteamGridDB asset warning ({game.title} {fname}): HTTP {e.code}")
        except Exception as e:
            write_log(f"SteamGridDB asset warning ({game.title} {fname}): {e}")
    return fetched_any
