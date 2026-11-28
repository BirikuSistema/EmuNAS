"""Registry of all 10 supported Linux emulators + user-defined custom emulators."""
from typing import Any, Optional

from ..system import sanitize_id
from .base import EmulatorPlugin
from .nintendo_dolphin import DolphinPlugin
from .ps1_duckstation import DuckStationPlugin
from .ps2_pcsx2 import PCSX2Plugin
from .ps3_rpcs3 import RPCS3Plugin
from .ps4_shadps4 import ShadPS4Plugin
from .switch2_lichii import LichiiPlugin
from .switch_eden import EdenPlugin
from .wiiu_cemu import CemuPlugin
from .xbox360_xenia import XeniaPlugin
from .xbox_xemu import XemuPlugin

_REGISTRY: list[EmulatorPlugin] = [
    LichiiPlugin(),
    EdenPlugin(),
    DolphinPlugin(),
    CemuPlugin(),
    DuckStationPlugin(),
    PCSX2Plugin(),
    RPCS3Plugin(),
    ShadPS4Plugin(),
    XemuPlugin(),
    XeniaPlugin(),
]

_BUILTIN_IDS = {e.id for e in _REGISTRY}

EXTENSION_SUGGESTIONS: dict[str, list[str]] = {
    "3ds": [".3ds", ".cci", ".cia", ".cxi"],
    "n3ds": [".3ds", ".cci", ".cia", ".cxi"],
    "nds": [".nds", ".dsi", ".zip"],
    "psp": [".iso", ".cso", ".pbp", ".chd"],
    "psvita": [".vpk", ".zip"],
    "gba": [".gba", ".zip"],
    "gb": [".gb", ".zip"],
    "gbc": [".gbc", ".zip"],
    "snes": [".sfc", ".smc", ".zip"],
    "nes": [".nes", ".fds", ".zip"],
    "n64": [".z64", ".n64", ".v64", ".zip"],
    "dreamcast": [".chd", ".gdi", ".cdi"],
    "saturn": [".chd", ".cue", ".iso"],
    "megadrive": [".md", ".bin", ".gen", ".zip"],
    "genesis": [".md", ".bin", ".gen", ".zip"],
    "arcade": [".zip", ".7z"],
    "mame": [".zip", ".7z", ".chd"],
    "fbneo": [".zip", ".7z"],
    "switch": [".nsp", ".xci", ".nsz", ".xcz"],
    "switch2": [".nup", ".nsp", ".xci", ".nsz", ".xcz"],
    "gc": [".rvz", ".iso", ".gcz"],
    "wii": [".rvz", ".wbfs", ".iso"],
    "wiiu": [".wua", ".wux", ".wud", ".rpx"],
    "psx": [".chd", ".cue", ".pbp"],
    "ps2": [".chd", ".iso", ".cso"],
    "ps3": [".iso", ".pkg"],
    "ps4": [".pkg", ".bin"],
    "xbox": [".xiso", ".iso"],
    "xbox360": [".iso", ".xex", ".zar"],
}


def suggest_extensions_for_system(sys_id: str) -> list[str]:
    low = (sys_id or "").strip().lower()
    return list(EXTENSION_SUGGESTIONS.get(low, [".zip", ".iso", ".bin"]))


def custom_spec_to_plugin(spec: dict[str, Any]) -> EmulatorPlugin:
    emu_id = sanitize_id(str(spec.get("id") or spec.get("name") or "custom"))
    name = str(spec.get("name") or emu_id).strip()
    sys_id = str(spec.get("system") or "").strip().lower()
    exts = [
        (e if e.startswith(".") else f".{e}").lower()
        for e in spec.get("rom_extensions", [])
        if str(e).strip()
    ]
    if not exts:
        exts = suggest_extensions_for_system(sys_id)
    saves_native = str(spec.get("saves_native_path") or "").strip()
    saves_map = [(saves_native, "")] if saves_native else []
    app_fname = f"{sanitize_id(name)}.AppImage"
    return EmulatorPlugin(
        id=emu_id,
        name=name,
        systems=[sys_id] if sys_id else [],
        rom_extensions=exts,
        appimage_filename=app_fname,
        github_repo="",
        supports_custom_appimage=True,
        is_custom=True,
        launch_args_template=str(spec.get("launch_args_template") or '"{rom}"'),
        config_format="none",
        config_relpath="",
        saves_subpath="",
        native_saves_relpaths=[saves_native] if saves_native else [],
        native_saves_map=saves_map,
    )


def get_all_emulators(cfg: Optional[dict[str, Any]] = None) -> list[EmulatorPlugin]:
    items = list(_REGISTRY)
    seen = {e.id for e in items}
    for spec in (cfg or {}).get("custom_emulators", []):
        if not isinstance(spec, dict):
            continue
        plugin = custom_spec_to_plugin(spec)
        if plugin.id and plugin.id not in seen:
            seen.add(plugin.id)
            items.append(plugin)
    return items


def get_emulator(emu_id: str, cfg: Optional[dict[str, Any]] = None) -> Optional[EmulatorPlugin]:
    for e in get_all_emulators(cfg):
        if e.id == emu_id:
            return e
    return None


def get_emulators_for_system(sys_id: str, cfg: Optional[dict[str, Any]] = None) -> list[EmulatorPlugin]:
    low = sys_id.lower()
    return [e for e in get_all_emulators(cfg) if low in e.systems]


def upsert_custom_emulator(cfg: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """Adds or updates a user-defined custom emulator in cfg['custom_emulators']."""
    name = str(spec.get("name") or "").strip()
    if not name:
        raise ValueError("Emulator name is required.")
    sys_id = str(spec.get("system") or "").strip().lower()
    if not sys_id:
        raise ValueError("System / ROMs folder is required.")

    raw_id = str(spec.get("id") or "").strip()
    emu_id = sanitize_id(raw_id or name).lower()
    if emu_id in _BUILTIN_IDS:
        emu_id = f"custom_{emu_id}"

    raw_exts = spec.get("rom_extensions", [])
    if isinstance(raw_exts, str):
        raw_exts = [x.strip() for x in re_split_exts(raw_exts)]
    exts = []
    for ext in raw_exts:
        cleaned = str(ext).strip().lower()
        if not cleaned:
            continue
        if not cleaned.startswith("."):
            cleaned = f".{cleaned}"
        if cleaned not in exts:
            exts.append(cleaned)
    if not exts:
        exts = suggest_extensions_for_system(sys_id)

    clean_spec = {
        "id": emu_id,
        "name": name,
        "system": sys_id,
        "rom_extensions": exts,
        "appimage_path": str(spec.get("appimage_path") or "").strip(),
        "custom_url": str(spec.get("custom_url") or "").strip(),
        "launch_args_template": str(spec.get("launch_args_template") or '"{rom}"').strip() or '"{rom}"',
        "saves_native_path": str(spec.get("saves_native_path") or "").strip(),
        "bios_subdir": str(spec.get("bios_subdir") or "").strip(),
    }

    customs = cfg.setdefault("custom_emulators", [])
    replaced = False
    for idx, cur in enumerate(customs):
        if isinstance(cur, dict) and cur.get("id") == emu_id:
            customs[idx] = clean_spec
            replaced = True
            break
    if not replaced:
        customs.append(clean_spec)

    emus_st = cfg.setdefault("emulators", {}).setdefault(emu_id, {})
    if clean_spec["appimage_path"]:
        emus_st["appimage_path"] = clean_spec["appimage_path"]
        emus_st["installed"] = True
        emus_st["install_mode"] = "appimage"
    if clean_spec["custom_url"]:
        emus_st["custom_url"] = clean_spec["custom_url"]
    if clean_spec["saves_native_path"]:
        emus_st["custom_saves_path"] = clean_spec["saves_native_path"]
    return clean_spec


def re_split_exts(raw: str) -> list[str]:
    return [part for chunk in raw.split(",") for part in chunk.split() if part.strip()]


def remove_custom_emulator(cfg: dict[str, Any], emu_id: str) -> bool:
    if emu_id in _BUILTIN_IDS:
        return False
    customs = cfg.get("custom_emulators", [])
    before = len(customs)
    cfg["custom_emulators"] = [c for c in customs if not (isinstance(c, dict) and c.get("id") == emu_id)]
    if isinstance(cfg.get("emulators"), dict):
        cfg["emulators"].pop(emu_id, None)
    return len(cfg["custom_emulators"]) < before
