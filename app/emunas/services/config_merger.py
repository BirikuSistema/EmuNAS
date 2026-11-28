"""Non-destructive configuration mergers for INI, QtINI, TOML, YAML, and XML."""
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

from ..config import bios_dir, detect_roms_path, detect_saves_path, share_emulation_nas_base, storage_dir
from ..emulators.base import EmulatorPlugin
from ..system import HOME, detect_hardware_profile, write_log


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_cfg_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def merge_ini_text(existing: str, patch: dict[str, dict[str, Any]]) -> str:
    """Merges nested {section: {key: val}} into INI/QtINI text preserving comments and user keys."""
    lines = existing.splitlines() if existing else []
    remaining = {sec: dict(kv) for sec, kv in patch.items()}
    out: list[str] = []
    cur_sec: Optional[str] = None

    def _flush_section(sec_name: Optional[str]):
        if sec_name and sec_name in remaining and remaining[sec_name]:
            for k, v in remaining[sec_name].items():
                out.append(f"{k}={v}")
            remaining[sec_name].clear()

    for line in lines:
        stripped = line.strip()
        m_sec = re.match(r"^\[([^\]]+)\]$", stripped)
        if m_sec:
            _flush_section(cur_sec)
            cur_sec = m_sec.group(1)
            out.append(line)
            continue
        if cur_sec and cur_sec in remaining and "=" in line and not stripped.startswith(("#", ";")):
            key = line.split("=", 1)[0].strip()
            if key in remaining[cur_sec]:
                val = remaining[cur_sec].pop(key)
                out.append(f"{key}={val}")
                continue
        out.append(line)

    _flush_section(cur_sec)

    for sec, kv in remaining.items():
        if not kv:
            continue
        if out and out[-1].strip() != "":
            out.append("")
        out.append(f"[{sec}]")
        for k, v in kv.items():
            out.append(f"{k}={v}")

    return "\n".join(out).rstrip() + "\n"


def _format_toml_val(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_format_toml_val(x) for x in v) + "]"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def _flatten_toml_sections(patch: dict[str, Any], prefix: str = "") -> dict[str, dict[str, Any]]:
    sections: dict[str, dict[str, Any]] = {}
    top_scalars: dict[str, Any] = {}
    for k, v in patch.items():
        if isinstance(v, dict):
            sub_name = f"{prefix}.{k}" if prefix else k
            nested = _flatten_toml_sections(v, sub_name)
            for nk, nv in nested.items():
                sections.setdefault(nk, {}).update(nv)
        else:
            top_scalars[k] = v
    if top_scalars:
        sections.setdefault(prefix, {}).update(top_scalars)
    return sections


def merge_toml_text(existing: str, patch: dict[str, Any]) -> str:
    """Non-destructive section-aware TOML patcher preserving user keys and comments."""
    sections = _flatten_toml_sections(patch)
    lines = existing.splitlines() if existing else []
    out: list[str] = []
    cur_sec = ""

    def _flush(sec: str):
        if sec in sections and sections[sec]:
            for k, v in sections[sec].items():
                out.append(f"{k} = {_format_toml_val(v)}")
            sections[sec].clear()

    for line in lines:
        stripped = line.strip()
        m_sec = re.match(r"^\[([^\]]+)\]$", stripped)
        if m_sec:
            _flush(cur_sec)
            cur_sec = m_sec.group(1).strip()
            out.append(line)
            continue
        if cur_sec in sections and "=" in line and not stripped.startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in sections[cur_sec]:
                val = sections[cur_sec].pop(key)
                out.append(f"{key} = {_format_toml_val(val)}")
                continue
        out.append(line)

    _flush(cur_sec)

    for sec, kv in sections.items():
        if not kv:
            continue
        if out and out[-1].strip() != "":
            out.append("")
        if sec:
            out.append(f"[{sec}]")
        for k, v in kv.items():
            out.append(f"{k} = {_format_toml_val(v)}")

    return "\n".join(out).rstrip() + "\n"


def _deep_merge_dict(base: dict, patch: dict) -> dict:
    res = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(res.get(k), dict):
            res[k] = _deep_merge_dict(res[k], v)
        else:
            res[k] = v
    return res


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    """Minimal indented YAML key-value parser (zero external dependencies)."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip().strip('"').strip("'")
        v = v.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        cur = stack[-1][1]
        if v == "":
            sub: dict[str, Any] = {}
            cur[k] = sub
            stack.append((indent, sub))
        else:
            if v.lower() == "true":
                parsed: Any = True
            elif v.lower() == "false":
                parsed = False
            elif re.match(r"^-?\d+$", v):
                parsed = int(v)
            else:
                parsed = v.strip('"').strip("'")
            cur[k] = parsed
    return root


def _dump_simple_yaml(data: dict[str, Any], indent: int = 0) -> list[str]:
    lines: list[str] = []
    pad = " " * indent
    for k, v in data.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{k}:")
            lines.extend(_dump_simple_yaml(v, indent + 2))
        elif isinstance(v, bool):
            lines.append(f"{pad}{k}: {'true' if v else 'false'}")
        elif isinstance(v, (int, float)):
            lines.append(f"{pad}{k}: {v}")
        else:
            lines.append(f"{pad}{k}: {v}")
    return lines


def merge_yaml_text(existing: str, patch: dict[str, Any]) -> str:
    try:
        import yaml  # type: ignore
        cur = yaml.safe_load(existing) if existing.strip() else {}
        if not isinstance(cur, dict):
            cur = {}
        merged = _deep_merge_dict(cur, patch)
        return yaml.safe_dump(merged, sort_keys=False, allow_unicode=True)
    except ImportError:
        cur = _parse_simple_yaml(existing) if existing.strip() else {}
        merged = _deep_merge_dict(cur, patch)
        return "\n".join(_dump_simple_yaml(merged)) + "\n"


def _apply_xml_patch(parent: ET.Element, patch: dict[str, Any]) -> None:
    for k, v in patch.items():
        child = parent.find(k)
        if child is None:
            child = ET.SubElement(parent, k)
        if isinstance(v, dict):
            _apply_xml_patch(child, v)
        else:
            child.text = str(v)


def merge_xml_text(existing: str, patch: dict[str, Any], root_tag: str = "content") -> str:
    if existing.strip():
        try:
            root = ET.fromstring(existing)
        except ET.ParseError:
            root = ET.Element(root_tag)
    else:
        root = ET.Element(root_tag)
    _apply_xml_patch(root, patch)
    tree = ET.ElementTree(root)
    try:
        ET.indent(tree, space="    ")
    except AttributeError:
        pass
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def merge_config_file(path: Path, fmt: str, patch: dict[str, Any], root_tag: str = "content") -> Path:
    existing = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    if fmt in ("ini", "qt_ini"):
        new_txt = merge_ini_text(existing, patch)
    elif fmt == "toml":
        new_txt = merge_toml_text(existing, patch)
    elif fmt == "yml":
        new_txt = merge_yaml_text(existing, patch)
    elif fmt == "xml":
        new_txt = merge_xml_text(existing, patch, root_tag=root_tag)
    else:
        raise ValueError(f"Unsupported config format: {fmt}")
    _atomic_write_text(path, new_txt)
    return path


def apply_emulator_profile(
    plugin: EmulatorPlugin,
    cfg: dict[str, Any],
    profile_override: Optional[str] = None,
    home_override: Optional[Path] = None,
) -> Path:
    from .bios import provision_bios
    from .emulator_manager import get_emulator_executable
    from .storage import link_unified_saves

    home = home_override or HOME
    emu_state = cfg.get("emulators", {}).get(plugin.id, {})
    prof_sel = profile_override or emu_state.get("profile") or cfg.get("hardware_profile") or "auto"
    effective_profile = detect_hardware_profile("" if prof_sel == "auto" else prof_sel)

    roms_dir = Path(cfg.get("roms_path") or detect_roms_path()).expanduser()
    b_dir = bios_dir(cfg)
    s_dir = detect_saves_path(cfg) / plugin.id
    st_loc = emu_state.get("storage_location", "local")
    st_dir = (storage_dir(cfg) / plugin.id) if plugin.heavy_storage_name else None
    if st_loc == "nas" and plugin.heavy_storage_name:
        for sh_item in cfg.get("shares", [])[:1]:
            st_dir = share_emulation_nas_base(sh_item) / "storage" / plugin.id
            break
    elif st_loc == "local" and plugin.heavy_storage_name and plugin.heavy_storage_name == plugin.saves_subpath:
        # e.g. Xenia: in local mode, content_root points directly to ~/Emulation/saves/xenia/content
        st_dir = None

    # Always link unified saves (never swallow OSError silently)
    link_unified_saves(plugin, cfg, home_override=home)

    try:
        provision_bios(plugin, b_dir, home_override=home, exe_path=get_emulator_executable(plugin, cfg))
    except OSError as e:
        write_log(f"BIOS provision warning ({plugin.id}): {e}")

    if not plugin.config_relpath or plugin.config_format == "none":
        return s_dir

    patch = plugin.build_profile_patch(effective_profile, roms_dir, b_dir, s_dir, st_dir)
    cfg_path = home / plugin.config_relpath
    written = merge_config_file(cfg_path, plugin.config_format, patch)

    if plugin.alt_config_relpath:
        alt_path = home / plugin.alt_config_relpath
        if alt_path.is_file():
            merge_config_file(alt_path, plugin.config_format, patch)

    if plugin.extra_config_relpath:
        extra_patch = plugin.build_extra_config_patch(effective_profile, roms_dir, b_dir, s_dir, st_dir)
        if extra_patch:
            merge_config_file(home / plugin.extra_config_relpath, plugin.config_format, extra_patch)

    return written
