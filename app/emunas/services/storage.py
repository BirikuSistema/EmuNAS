"""Unified per-emulator saves linking/migration via transactional symlinks and hybrid heavy storage."""
import os
import re
import shutil
from pathlib import Path
from typing import Optional

from ..config import detect_saves_path, emulation_base_dir, save_cfg, share_emulation_nas_base, storage_dir
from ..emulators import get_all_emulators
from ..emulators.base import EmulatorPlugin
from ..system import HOME, sh, write_log
from .saves import _atomic_copy_file, _walk_saves_files


def _merge_dir_contents(src: Path, dst: Path) -> int:
    """Copies files from src into dst without overwriting newer files in dst."""
    if not src.exists() or src.is_symlink():
        return 0
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime:
            _atomic_copy_file(src, dst)
            return 1
        return 0

    dst.mkdir(parents=True, exist_ok=True)
    moved = 0
    files = _walk_saves_files(src)
    for rel, src_f in files.items():
        dst_f = dst / rel
        if not dst_f.exists() or src_f.stat().st_mtime > dst_f.stat().st_mtime:
            _atomic_copy_file(src_f, dst_f)
            moved += 1
    return moved


def _resolve_native_path(raw: str, home: Path) -> Path:
    s = (raw or "").strip()
    if s == "~":
        return home
    if s.startswith("~/"):
        return home / s[2:]
    if os.path.isabs(s):
        return Path(s)
    return home / s


def _maybe_grant_flatpak_access(native_path: Path, cfg: dict, home_override: Optional[Path]) -> None:
    if home_override is not None or not shutil.which("flatpak"):
        return
    m = re.search(r"/\.var/app/([^/]+)/", str(native_path))
    if not m:
        return
    app_id = m.group(1)
    emu_base = str(emulation_base_dir(cfg))
    sh(["flatpak", "override", "--user", f"--filesystem={emu_base}", app_id], timeout=8)


def _transactional_symlink_dir(native_path: Path, unified_target: Path) -> None:
    """Merges existing native saves into unified_target, removes native_path safely, and creates symlink."""
    unified_target.mkdir(parents=True, exist_ok=True)
    if os.path.abspath(str(native_path)) == os.path.abspath(str(unified_target)):
        return

    if native_path.is_symlink():
        if os.path.realpath(str(native_path)) == os.path.realpath(str(unified_target)):
            return
        if native_path.is_dir():
            # Copy files out of old symlink target before repointing
            for rel, src_f in _walk_saves_files(native_path).items():
                dst_f = unified_target / rel
                if not dst_f.exists() or src_f.stat().st_mtime > dst_f.stat().st_mtime:
                    _atomic_copy_file(src_f, dst_f)
        native_path.unlink()
    elif native_path.exists():
        if native_path.is_dir():
            expected = _walk_saves_files(native_path)
            _merge_dir_contents(native_path, unified_target)
            for rel in expected:
                if not (unified_target / rel).exists():
                    raise OSError(f"Transactional save copy verification failed for {rel}")
            shutil.rmtree(native_path)
        else:
            _merge_dir_contents(native_path, unified_target / native_path.name)
            native_path.unlink()

    native_path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(str(unified_target), str(native_path))


def _link_file_save(native_path: Path, unified_target: Path) -> None:
    """Migrates single-file save (e.g. xemu eeprom.bin) without leaving a dangling symlink."""
    unified_target.parent.mkdir(parents=True, exist_ok=True)
    if native_path.is_symlink():
        if not unified_target.exists():
            native_path.unlink(missing_ok=True)
            return
        if os.path.realpath(str(native_path)) == os.path.realpath(str(unified_target)):
            return
        native_path.unlink()
    elif native_path.is_file():
        _merge_dir_contents(native_path, unified_target)
        if unified_target.is_file():
            native_path.unlink()

    if unified_target.is_file() and not native_path.exists():
        native_path.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(str(unified_target), str(native_path))


def _read_switch_profile_uuid_tuples(profiles_dat: Path) -> list[tuple[str, str, str]]:
    """
    Reads active 128-bit Switch profile UUIDs from Yuzu/Eden/Lichii profiles.dat.
    Format: 0x10-byte header + up to 8 slots of 0xC8 bytes each; slot[0:16] is Common::UUID.
    Returns list of (reversed_hex, u64_le_hex, big_endian_hex) uppercase strings.
    """
    if not profiles_dat.is_file():
        return []
    try:
        data = profiles_dat.read_bytes()
    except OSError:
        return []
    out: list[tuple[str, str, str]] = []
    stride = 0xC8
    header = 0x10
    for slot in range(8):
        off = header + slot * stride
        if off + 16 > len(data):
            break
        u = data[off : off + 16]
        if not any(u):
            continue
        cand_rev = u[::-1].hex().upper()
        cand_u64 = u[0:8][::-1].hex().upper() + u[8:16][::-1].hex().upper()
        cand_be = u.hex().upper()
        out.append((cand_rev, cand_u64, cand_be))
    return out


def _active_switch_nand_dir(plugin: EmulatorPlugin, cfg: dict, home: Path) -> Optional[Path]:
    if not plugin.heavy_storage_name:
        return None
    st_loc = cfg.get("emulators", {}).get(plugin.id, {}).get("storage_location", "local")
    if st_loc == "nas":
        nas_base = _find_nas_storage_base(cfg)
        if nas_base is not None:
            return nas_base / plugin.id / plugin.heavy_storage_name
    return storage_dir(cfg) / plugin.id / plugin.heavy_storage_name


def _migrate_switch_nand_metadata(plugin: EmulatorPlugin, cfg: dict, home: Path) -> None:
    """
    For Switch/Switch2 emulators (Eden/Lichii), migrates existing nand/system/ (including
    profiles.dat) from ~/.local/share/<id>/nand to active storage nand dir and symlinks
    ~/.local/share/<id>/nand -> active storage nand dir so profile UUIDs never split.
    """
    if plugin.heavy_storage_name != "nand" or not plugin.heavy_storage_native_relpath:
        return
    native_nand = home / plugin.heavy_storage_native_relpath
    active_nand = _active_switch_nand_dir(plugin, cfg, home)
    if active_nand is None:
        return
    if os.path.abspath(str(native_nand)) == os.path.abspath(str(active_nand)):
        return

    active_nand.mkdir(parents=True, exist_ok=True)
    if native_nand.is_dir() and not native_nand.is_symlink():
        # Migrate system/ and user/ non-save files (user/save goes via link_unified_saves)
        for item in list(native_nand.iterdir()):
            if item.name == "user":
                user_dst = active_nand / "user"
                user_dst.mkdir(parents=True, exist_ok=True)
                for sub in list(item.iterdir()):
                    if sub.name == "save":
                        continue
                    _merge_dir_contents(sub, user_dst / sub.name)
                continue
            _merge_dir_contents(item, active_nand / item.name)
        # Only remove and link native_nand after user/save is preserved if needed
        save_src = native_nand / "user" / "save"
        if save_src.exists() and not save_src.is_symlink():
            unified_save = detect_saves_path(cfg) / plugin.id / (plugin.saves_subpath or "nand/user/save")
            _merge_dir_contents(save_src, unified_save)
        shutil.rmtree(native_nand, ignore_errors=True)

    if native_nand.is_symlink():
        if os.path.realpath(str(native_nand)) != os.path.realpath(str(active_nand)):
            native_nand.unlink()
            os.symlink(str(active_nand), str(native_nand))
    elif not native_nand.exists():
        native_nand.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(str(active_nand), str(native_nand))


def reconcile_switch_save_profiles(
    plugin: EmulatorPlugin,
    cfg: dict,
    home_override: Optional[Path] = None,
    log=None,
) -> int:
    """
    Merges any orphaned 32-hex profile save folders under nand/user/save/0000000000000000/
    into the active profile UUID registered in profiles.dat, preventing Switch/Switch2
    'save directories with no attached profile' errors across devices or path migrations.
    """
    if plugin.id not in ("eden", "lichii") and plugin.heavy_storage_name != "nand":
        return 0
    home = home_override or HOME
    active_nand = _active_switch_nand_dir(plugin, cfg, home)
    rel_prof = Path("system") / "save" / "8000000000000010" / "su" / "avators" / "profiles.dat"

    candidates_files: list[Path] = []
    if active_nand is not None:
        candidates_files.append(active_nand / rel_prof)
    if plugin.heavy_storage_native_relpath:
        candidates_files.append(home / plugin.heavy_storage_native_relpath / rel_prof)

    slots: list[tuple[str, str, str]] = []
    for pf in candidates_files:
        slots = _read_switch_profile_uuid_tuples(pf)
        if slots:
            break
    if not slots:
        return 0

    slot_zero = detect_saves_path(cfg) / plugin.id / "nand" / "user" / "save" / "0000000000000000"
    if not slot_zero.is_dir():
        return 0

    existing_dirs = [
        Path(e.path)
        for e in os.scandir(slot_zero)
        if e.is_dir(follow_symlinks=False) and re.fullmatch(r"[0-9A-Fa-f]{32}", e.name)
    ]
    if not existing_dirs:
        return 0

    existing_upper = {p.name.upper(): p for p in existing_dirs}
    all_valid_upper = {c for tup in slots for c in tup}

    # Determine primary target UUID from active profiles.dat
    primary_uuid = slots[0][0]
    for tup in slots:
        for cand in tup:
            if cand in existing_upper:
                primary_uuid = cand
                break
        else:
            continue
        break

    orphaned = [p for up_name, p in existing_upper.items() if up_name not in all_valid_upper]
    if not orphaned:
        return 0

    target_dir = slot_zero / primary_uuid
    target_dir.mkdir(parents=True, exist_ok=True)
    merged_count = 0
    for orphan_dir in orphaned:
        expected = _walk_saves_files(orphan_dir)
        _merge_dir_contents(orphan_dir, target_dir)
        ok = all((target_dir / rel).exists() for rel in expected)
        if ok:
            shutil.rmtree(orphan_dir, ignore_errors=True)
            merged_count += 1
            msg = f"Reconciled Switch profile {orphan_dir.name} -> {primary_uuid} ({plugin.id})"
            write_log(msg)
            if log:
                log(msg)
    return merged_count


def reconcile_all_switch_profiles(cfg: dict, home_override: Optional[Path] = None, log=None) -> int:
    total = 0
    for plugin in get_all_emulators(cfg):
        if plugin.id in ("eden", "lichii"):
            total += reconcile_switch_save_profiles(plugin, cfg, home_override=home_override, log=log)
    return total


def link_unified_saves(
    plugin: EmulatorPlugin,
    cfg: dict,
    home_override: Optional[Path] = None,
) -> Path:
    """
    Connects an emulator's native save directories (and heavy_storage save subdirs,
    or any user-provided custom_saves_path) to ~/Emulation/saves/<id>/ via
    transactional symlinks, migrating any existing saves first.
    """
    home = home_override or HOME
    unified_base = detect_saves_path(cfg) / plugin.id
    unified_base.mkdir(parents=True, exist_ok=True)

    # Preserve Switch/Switch2 system profiles.dat before redirecting nand/user/save
    _migrate_switch_nand_metadata(plugin, cfg, home)

    mappings = list(plugin.effective_saves_map())
    custom_saves = (cfg.get("emulators", {}).get(plugin.id, {}).get("custom_saves_path") or "").strip()
    if custom_saves:
        custom_resolved = os.path.abspath(str(_resolve_native_path(custom_saves, home)))
        existing_resolved = {os.path.abspath(str(_resolve_native_path(r, home))) for r, _ in mappings}
        if custom_resolved not in existing_resolved:
            mappings.append((custom_saves, ""))

    primary_target = (unified_base / plugin.saves_subpath) if plugin.saves_subpath else unified_base
    if not (plugin.heavy_storage_is_file and plugin.saves_subpath.endswith(".bin")):
        primary_target.mkdir(parents=True, exist_ok=True)

    for raw_native, unified_sub in mappings:
        if not raw_native:
            continue
        native_path = _resolve_native_path(raw_native, home)
        unified_target = (unified_base / unified_sub) if unified_sub else unified_base
        is_file_save = (plugin.heavy_storage_is_file and unified_sub.endswith(".bin")) or (
            native_path.is_file() and not native_path.is_symlink()
        )
        if is_file_save:
            _link_file_save(native_path, unified_target)
        else:
            _transactional_symlink_dir(native_path, unified_target)
        _maybe_grant_flatpak_access(native_path, cfg, home_override)

    # Also unify saves inside heavy storage directory (e.g. storage/eden/nand/user/save -> saves/eden/nand/user/save)
    if plugin.heavy_storage_name and plugin.storage_saves_relpath:
        st_save_local = storage_dir(cfg) / plugin.id / plugin.heavy_storage_name / plugin.storage_saves_relpath
        _transactional_symlink_dir(st_save_local, primary_target)

        st_loc = cfg.get("emulators", {}).get(plugin.id, {}).get("storage_location", "local")
        if st_loc == "nas":
            nas_base = _find_nas_storage_base(cfg)
            if nas_base is not None and nas_base.parent.exists():
                try:
                    _transactional_symlink_dir(
                        nas_base / plugin.id / plugin.heavy_storage_name / plugin.storage_saves_relpath,
                        primary_target,
                    )
                except OSError as e:
                    write_log(f"NAS heavy storage symlink notice ({plugin.id}): {e}")
    elif plugin.heavy_storage_name and plugin.heavy_storage_name == plugin.saves_subpath:
        st_local = storage_dir(cfg) / plugin.id / plugin.heavy_storage_name
        if st_local.exists():
            _transactional_symlink_dir(st_local, primary_target)

    reconcile_switch_save_profiles(plugin, cfg, home_override=home)

    return primary_target


def is_saves_unified(
    plugin: EmulatorPlugin,
    cfg: dict,
    home_override: Optional[Path] = None,
) -> bool:
    """Checks whether the emulator's native save paths resolve inside ~/Emulation/saves/<id>/."""
    home = home_override or HOME
    unified_base = detect_saves_path(cfg) / plugin.id
    unified_base_real = os.path.realpath(str(unified_base))

    mappings = list(plugin.effective_saves_map())
    custom_saves = (cfg.get("emulators", {}).get(plugin.id, {}).get("custom_saves_path") or "").strip()
    if custom_saves:
        mappings.append((custom_saves, ""))
    if not mappings:
        return False

    linked_any = False
    for raw_native, unified_sub in mappings:
        if not raw_native:
            continue
        native_path = _resolve_native_path(raw_native, home)
        unified_target = (unified_base / unified_sub) if unified_sub else unified_base
        if plugin.heavy_storage_is_file and unified_sub.endswith(".bin"):
            if native_path.is_file() and not native_path.is_symlink():
                return False
            if native_path.is_symlink():
                if os.path.realpath(str(native_path)) != os.path.realpath(str(unified_target)):
                    return False
                linked_any = True
            else:
                # Config points eeprom_path directly into saves/<id>/
                if plugin.config_relpath:
                    cfg_p = home / plugin.config_relpath
                    if cfg_p.is_file():
                        txt = cfg_p.read_text(encoding="utf-8", errors="ignore")
                        if str(unified_target) in txt or str(unified_base) in txt:
                            linked_any = True
            continue

        if native_path.is_symlink():
            real_target = os.path.realpath(str(native_path))
            if real_target == unified_base_real or real_target.startswith(unified_base_real + os.sep):
                linked_any = True
            else:
                return False
        elif native_path.exists():
            return False

    if not linked_any:
        return False

    if plugin.heavy_storage_name and plugin.storage_saves_relpath:
        st_save_local = storage_dir(cfg) / plugin.id / plugin.heavy_storage_name / plugin.storage_saves_relpath
        if not st_save_local.is_symlink():
            return False
        st_real = os.path.realpath(str(st_save_local))
        if not (st_real == unified_base_real or st_real.startswith(unified_base_real + os.sep)):
            return False

    return True


def _find_nas_storage_base(cfg: dict) -> Optional[Path]:
    for s in cfg.get("shares", [])[:1]:
        return share_emulation_nas_base(s) / "storage"
    return None


def switch_heavy_storage(
    log,
    plugin: EmulatorPlugin,
    cfg: dict,
    target_location: str,
    home_override: Optional[Path] = None,
) -> Path:
    """
    Switches heavy storage (nand, dev_hdd0, games, mlc01, xbox_hdd.qcow2, content)
    between 'local' and 'nas', while keeping ~/Emulation/saves/<id>/ isolated on local disk.
    """
    if target_location not in ("local", "nas"):
        raise ValueError(f"Invalid storage location: {target_location}")
    if not plugin.heavy_storage_name:
        raise RuntimeError(f"{plugin.name} does not use separate heavy storage.")

    home = home_override or HOME
    local_target = storage_dir(cfg) / plugin.id / plugin.heavy_storage_name
    nas_base = _find_nas_storage_base(cfg)
    if target_location == "nas" and nas_base is None:
        raise RuntimeError("No NAS share configured for heavy storage.")

    dst_target = local_target if target_location == "local" else (nas_base / plugin.id / plugin.heavy_storage_name)
    src_target = (nas_base / plugin.id / plugin.heavy_storage_name) if (target_location == "local" and nas_base) else local_target

    if plugin.heavy_storage_is_file:
        dst_target.parent.mkdir(parents=True, exist_ok=True)
    else:
        dst_target.mkdir(parents=True, exist_ok=True)

    # Migrate data from previous location if present
    if src_target.exists() and os.path.realpath(str(src_target)) != os.path.realpath(str(dst_target)):
        if log:
            log(f"Migrating {plugin.heavy_storage_name} -> {target_location}...")
        _merge_dir_contents(src_target, dst_target)

    # Link native emulator path to active storage target
    if plugin.heavy_storage_native_relpath:
        native_p = home / plugin.heavy_storage_native_relpath
        if native_p.is_symlink():
            if os.readlink(native_p) != str(dst_target):
                native_p.unlink()
                os.symlink(str(dst_target), str(native_p))
        elif native_p.exists():
            _merge_dir_contents(native_p, dst_target)
            if native_p.is_dir():
                shutil.rmtree(native_p, ignore_errors=True)
            else:
                native_p.unlink(missing_ok=True)
            native_p.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(str(dst_target), str(native_p))
        else:
            native_p.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(str(dst_target), str(native_p))

    # Ensure saves remain isolated on local disk
    try:
        link_unified_saves(plugin, cfg, home_override=home)
    except OSError as e:
        write_log(f"Saves isolation warning ({plugin.id}): {e}")

    cfg.setdefault("emulators", {}).setdefault(plugin.id, {})["storage_location"] = target_location
    save_cfg(cfg)
    return dst_target


def get_emulator_saves_summary(cfg: dict) -> list[dict]:
    """Returns per-emulator save file counts and sizes in ~/Emulation/saves/."""
    saves_root = detect_saves_path(cfg)
    summary = []
    for plugin in get_all_emulators(cfg):
        emu_dir = saves_root / plugin.id
        files = _walk_saves_files(emu_dir) if emu_dir.is_dir() else {}
        total_bytes = 0
        for p in files.values():
            try:
                total_bytes += p.stat().st_size
            except OSError:
                pass
        summary.append({
            "id": plugin.id,
            "name": plugin.name,
            "files": len(files),
            "bytes": total_bytes,
        })
    return summary
