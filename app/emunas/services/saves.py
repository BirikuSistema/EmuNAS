"""Optimized saves sync (mtime+size fast check), gzip level 6, shallow backup scan, and configurable rotation."""
import datetime
import os
import re
import shutil
import socket
import stat
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Optional

from ..config import (
    LEGACY_SAVES_BACKUP_DIR,
    MAX_SAVES_BACKUPS,
    detect_saves_path,
    get_max_saves_backups,
    share_emulation_nas_base,
    share_mountpoint,
)
from ..system import sanitize_id, write_log
from .mounts import is_net_mounted, trigger_and_verify_mount


def _migrate_legacy_backups(target_bdir: Path):
    try:
        if not LEGACY_SAVES_BACKUP_DIR.is_dir():
            return
        if os.path.abspath(str(LEGACY_SAVES_BACKUP_DIR)) == os.path.abspath(str(target_bdir)):
            return
        legacy_tars = [
            Path(e.path)
            for e in os.scandir(LEGACY_SAVES_BACKUP_DIR)
            if e.is_file() and e.name.startswith("saves_") and e.name.endswith(".tar.gz")
        ]
        if legacy_tars:
            target_bdir.mkdir(parents=True, exist_ok=True)
            for p in legacy_tars:
                dst = target_bdir / p.name
                if not dst.exists():
                    shutil.move(str(p), str(dst))
                else:
                    p.unlink(missing_ok=True)
        shutil.rmtree(LEGACY_SAVES_BACKUP_DIR / "overwritten", ignore_errors=True)
        if not any(LEGACY_SAVES_BACKUP_DIR.iterdir()):
            LEGACY_SAVES_BACKUP_DIR.rmdir()
    except OSError:
        pass


def detect_saves_backups_path(cfg: Optional[dict] = None, local_saves: Optional[Path] = None) -> Path:
    base_saves = local_saves if local_saves is not None else detect_saves_path(cfg)
    bdir = base_saves.parent / "saves_backups"
    _migrate_legacy_backups(bdir)
    return bdir


def _saves_nas_dir(s: dict) -> Path:
    return share_emulation_nas_base(s) / "saves"


def _saves_nas_backups_dir(s: dict) -> Path:
    return share_emulation_nas_base(s) / "saves_backups"


def _hostname_tag() -> str:
    return sanitize_id(socket.gethostname() or "steamos")


def _ignored_save_name(name: str) -> bool:
    low = name.lower()
    return (
        name in (".DS_Store", "Thumbs.db", "desktop.ini")
        or name.startswith(".emunas")
        or low.endswith((".tmp", ".bak.tmp", ".part", ".lck", ".qcow2"))
    )


def _walk_saves_files(root_dir: Path) -> dict[str, Path]:
    """Walks root_dir following directory symlinks (with inode cycle guard) returning {rel_posix: Path}."""
    result: dict[str, Path] = {}
    if not root_dir.exists():
        return result
    seen_dirs: set[tuple[int, int]] = set()
    try:
        st_root = os.stat(root_dir)
        seen_dirs.add((st_root.st_dev, st_root.st_ino))
    except OSError:
        return result

    def _walk(cur_dir: Path, rel_prefix: str):
        try:
            entries = sorted(os.scandir(cur_dir), key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            name = entry.name
            if _ignored_save_name(name):
                continue
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            full_path = cur_dir / name
            try:
                st = os.stat(full_path)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                key = (st.st_dev, st.st_ino)
                if key in seen_dirs:
                    continue
                seen_dirs.add(key)
                _walk(full_path, rel)
            elif stat.S_ISREG(st.st_mode):
                result[rel] = full_path

    _walk(root_dir, "")
    return result


def _atomic_copy_file(src: Path, dst: Path):
    if not dst.parent.is_dir():
        dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_tmp_", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        shutil.copyfile(str(src), str(tmp_path))
        try:
            shutil.copystat(str(src), str(tmp_path))
        except OSError:
            try:
                st = os.stat(src)
                os.utime(tmp_path, (st.st_atime, st.st_mtime))
            except OSError:
                pass
        os.replace(str(tmp_path), str(dst))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _scan_backup_archives_shallow(backup_dir: Path) -> list[Path]:
    """Shallow os.scandir for saves_*.tar.gz (avoids slow network rglob)."""
    if not backup_dir.is_dir():
        return []
    archives: list[Path] = []
    try:
        for e in os.scandir(backup_dir):
            if e.is_file() and e.name.startswith("saves_") and e.name.endswith(".tar.gz"):
                archives.append(Path(e.path))
    except OSError:
        pass
    return archives


def _prune_old_backups(backup_dir: Path, keep: int = MAX_SAVES_BACKUPS, protect: Optional[Path] = None):
    if not backup_dir.is_dir():
        return
    try:
        shutil.rmtree(backup_dir / "overwritten", ignore_errors=True)
    except OSError:
        pass
    try:
        prot_abs = os.path.abspath(str(protect)) if protect is not None else ""
        all_archives = _scan_backup_archives_shallow(backup_dir)
        all_archives.sort(
            key=lambda p: (1 if os.path.abspath(str(p)) == prot_abs else 0, p.stat().st_mtime, p.name),
            reverse=True,
        )
        for old in all_archives[keep:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def _write_tar_snapshot(files: dict[str, Path], bdir: Path, prefix_name: str, keep: int = MAX_SAVES_BACKUPS) -> Path:
    bdir.mkdir(parents=True, exist_ok=True)
    name = f"{prefix_name}.tar.gz"
    out_path = bdir / name
    if out_path.exists():
        idx = 2
        while (bdir / f"{prefix_name}_{idx}.tar.gz").exists():
            idx += 1
        name = f"{prefix_name}_{idx}.tar.gz"
        out_path = bdir / name

    fd, tmp = tempfile.mkstemp(prefix=".emunas_bak_", suffix=".tar.gz", dir=str(bdir))
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        with tarfile.open(tmp_path, "w:gz", compresslevel=6) as tf:
            for rel, src_file in sorted(files.items()):
                tf.add(str(src_file), arcname=rel, recursive=False)
        os.replace(str(tmp_path), str(out_path))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    _prune_old_backups(bdir, keep=keep, protect=out_path)
    return out_path


def create_saves_backup(
    local_saves: Path,
    nas_backups_root: Optional[Path] = None,
    reason: str = "pre-sync",
    local_backup_dir: Optional[Path] = None,
    emulator_filter: Optional[str] = None,
    keep: Optional[int] = None,
    cfg: Optional[dict] = None,
) -> Optional[Path]:
    max_keep = keep if keep is not None else get_max_saves_backups(cfg)
    scan_root = (local_saves / emulator_filter) if emulator_filter else local_saves
    raw_files = _walk_saves_files(scan_root)
    if not raw_files:
        return None
    files = {f"{emulator_filter}/{k}" if emulator_filter else k: v for k, v in raw_files.items()}
    bdir = local_backup_dir or detect_saves_backups_path(cfg=cfg, local_saves=local_saves)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    host = _hostname_tag()
    emu_tag = f"_{sanitize_id(emulator_filter)}" if emulator_filter else ""
    prefix = f"saves_{stamp}_{host}_local{emu_tag}_{sanitize_id(reason)}"
    out_path = _write_tar_snapshot(files, bdir, prefix, keep=max_keep)

    if nas_backups_root is not None:
        try:
            nas_backups_root.mkdir(parents=True, exist_ok=True)
            _atomic_copy_file(out_path, nas_backups_root / out_path.name)
            _prune_old_backups(nas_backups_root, keep=max_keep)
        except OSError as e:
            write_log(f"NAS backup copy warning: {e}")

    return out_path


def create_nas_saves_backup(
    nas_saves: Path,
    nas_backups_root: Optional[Path] = None,
    local_backup_dir: Optional[Path] = None,
    share_id: str = "nas",
    reason: str = "pre-sync",
    emulator_filter: Optional[str] = None,
    keep: Optional[int] = None,
    cfg: Optional[dict] = None,
) -> Optional[Path]:
    max_keep = keep if keep is not None else get_max_saves_backups(cfg)
    scan_root = (nas_saves / emulator_filter) if emulator_filter else nas_saves
    raw_files = _walk_saves_files(scan_root)
    if not raw_files:
        return None
    files = {f"{emulator_filter}/{k}" if emulator_filter else k: v for k, v in raw_files.items()}
    bdir = local_backup_dir or detect_saves_backups_path(cfg=cfg)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    emu_tag = f"_{sanitize_id(emulator_filter)}" if emulator_filter else ""
    prefix = f"saves_{stamp}_NAS_{sanitize_id(share_id)}{emu_tag}_{sanitize_id(reason)}"
    out_path = _write_tar_snapshot(files, bdir, prefix, keep=max_keep)

    if nas_backups_root is not None:
        try:
            nas_backups_root.mkdir(parents=True, exist_ok=True)
            _atomic_copy_file(out_path, nas_backups_root / out_path.name)
            _prune_old_backups(nas_backups_root, keep=max_keep)
        except OSError as e:
            write_log(f"NAS snapshot copy warning: {e}")

    return out_path


def _stats_match(st_a: os.stat_result, st_b: os.stat_result) -> bool:
    """Fast metadata check: skip expensive byte-by-byte network reads when size & mtime (±2s) match."""
    return st_a.st_size == st_b.st_size and abs(st_a.st_mtime - st_b.st_mtime) <= 2.0


def sync_saves_for_share(
    log,
    cfg: dict,
    s: dict,
    force_backup: bool = False,
    direction: str = "auto",
    local_saves_override: Optional[Path] = None,
    local_backup_dir: Optional[Path] = None,
    require_mount_check: bool = True,
    emulator_filter: Optional[str] = None,
) -> dict:
    if direction not in ("auto", "upload", "download"):
        raise ValueError(f"Invalid saves sync direction: {direction}")
    if require_mount_check:
        mp = share_mountpoint(s)
        if not trigger_and_verify_mount(s, timeout_sec=15, require_subdir=False) or not is_net_mounted(mp):
            raise RuntimeError(f"NAS share «{s['name']}» is not mounted.")

    local_saves = local_saves_override or detect_saves_path(cfg)
    local_saves.mkdir(parents=True, exist_ok=True)
    nas_saves = _saves_nas_dir(s)
    nas_backups_root = _saves_nas_backups_dir(s)
    nas_saves.mkdir(parents=True, exist_ok=True)
    nas_backups_root.mkdir(parents=True, exist_ok=True)
    bdir = local_backup_dir or detect_saves_backups_path(cfg, local_saves=local_saves)
    bdir.mkdir(parents=True, exist_ok=True)

    loc_scan = (local_saves / emulator_filter) if emulator_filter else local_saves
    nas_scan = (nas_saves / emulator_filter) if emulator_filter else nas_saves

    # Reconcile multi-machine profile UUIDs BEFORE diffing so orphaned folders don't ping-pong
    try:
        from .storage import reconcile_all_emulator_profiles
        reconcile_all_emulator_profiles(
            cfg,
            nas_saves_root=nas_saves,
            local_saves_override=local_saves,
            log=log,
        )
    except Exception as e:  # noqa: BLE001
        write_log(f"Pre-sync profile reconcile notice: {e}")

    loc_files = _walk_saves_files(loc_scan)
    nas_files = _walk_saves_files(nas_scan)

    loc_dst_base = (local_saves / emulator_filter) if emulator_filter else local_saves
    nas_dst_base = (nas_saves / emulator_filter) if emulator_filter else nas_saves

    to_nas, to_local = [], []
    for rel in sorted(set(loc_files) | set(nas_files)):
        in_loc = rel in loc_files
        in_nas = rel in nas_files
        if direction == "upload":
            if in_loc and not in_nas:
                to_nas.append((rel, loc_files[rel], nas_dst_base / rel, False))
            elif in_loc and in_nas:
                if not _stats_match(os.stat(loc_files[rel]), os.stat(nas_files[rel])):
                    to_nas.append((rel, loc_files[rel], nas_dst_base / rel, True))
        elif direction == "download":
            if in_nas and not in_loc:
                to_local.append((rel, nas_files[rel], loc_dst_base / rel, False))
            elif in_loc and in_nas:
                if not _stats_match(os.stat(loc_files[rel]), os.stat(nas_files[rel])):
                    to_local.append((rel, nas_files[rel], loc_dst_base / rel, True))
        else:
            if in_loc and not in_nas:
                to_nas.append((rel, loc_files[rel], nas_dst_base / rel, False))
            elif in_nas and not in_loc:
                to_local.append((rel, nas_files[rel], loc_dst_base / rel, False))
            else:
                st_l = os.stat(loc_files[rel])
                st_n = os.stat(nas_files[rel])
                if _stats_match(st_l, st_n):
                    continue
                if st_l.st_mtime >= st_n.st_mtime:
                    to_nas.append((rel, loc_files[rel], nas_dst_base / rel, True))
                else:
                    to_local.append((rel, nas_files[rel], loc_dst_base / rel, True))

    max_keep = get_max_saves_backups(cfg)
    local_bak, nas_bak = None, None
    if to_nas or to_local or force_backup:
        log(f"Backup ({s['name']})...")
        reason = f"pre-{direction}"
        local_bak = create_saves_backup(
            local_saves,
            nas_backups_root,
            reason=reason,
            local_backup_dir=bdir,
            emulator_filter=emulator_filter,
            keep=max_keep,
            cfg=cfg,
        )
        nas_bak = create_nas_saves_backup(
            nas_saves,
            nas_backups_root,
            local_backup_dir=bdir,
            share_id=s["id"],
            reason=reason,
            emulator_filter=emulator_filter,
            keep=max_keep,
            cfg=cfg,
        )

    if to_nas or to_local:
        log(f"Sync saves ({s['name']})...")

    for _rel, src_f, dst_f, _overwrite in to_nas:
        _atomic_copy_file(src_f, dst_f)

    for _rel, src_f, dst_f, _overwrite in to_local:
        _atomic_copy_file(src_f, dst_f)

    if to_local:
        try:
            from .storage import reconcile_all_emulator_profiles
            reconcile_all_emulator_profiles(
                cfg,
                nas_saves_root=nas_saves,
                local_saves_override=local_saves,
                log=log,
            )
        except Exception as e:  # noqa: BLE001
            write_log(f"Post-sync profile reconcile notice: {e}")

    _prune_old_backups(bdir, keep=max_keep)
    if nas_backups_root.is_dir():
        _prune_old_backups(nas_backups_root, keep=max_keep)

    cfg["last_saves_sync"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    return {
        "uploaded": len(to_nas),
        "downloaded": len(to_local),
        "backup": str(local_bak or nas_bak or ""),
        "local_backup": str(local_bak) if local_bak else "",
        "nas_backup": str(nas_bak) if nas_bak else "",
        "direction": direction,
    }


def parse_backup_metadata(name: str, mtime: float = 0.0) -> dict:
    origin = "nas" if "_NAS_" in name else "local"
    low = name.lower()
    if "manual" in low:
        kind = "manual"
    elif "restore" in low:
        kind = "restore"
    else:
        kind = "auto"
    m = re.match(r"^saves_(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})_", name)
    if m:
        date_str = f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)}"
    elif mtime > 0:
        date_str = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
    else:
        date_str = name
    return {"date": date_str, "origin": origin, "kind": kind}


def list_saves_backups(cfg: dict, local_backup_dir: Optional[Path] = None, require_mounted: bool = True) -> list[dict]:
    """Side-effect-free listing of local and mounted NAS backups."""
    bdir = local_backup_dir or detect_saves_backups_path(cfg)
    seen_names: set[str] = set()
    items: list[dict] = []

    def _scan(d: Path, loc_label: str):
        for p in _scan_backup_archives_shallow(d):
            if p.name in seen_names:
                continue
            seen_names.add(p.name)
            try:
                st = p.stat()
                meta = parse_backup_metadata(p.name, st.st_mtime)
                items.append({
                    "name": p.name,
                    "path": str(p),
                    "location": loc_label,
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                    "date": meta["date"],
                    "origin": meta["origin"],
                    "kind": meta["kind"],
                })
            except OSError:
                pass

    _scan(bdir, "Local")
    for s in cfg.get("shares", []):
        if s.get("sync_saves") and (not require_mounted or is_net_mounted(share_mountpoint(s))):
            _scan(_saves_nas_backups_dir(s), f"NAS ({s['name']})")

    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items[:get_max_saves_backups(cfg)]


def prune_backups_to_limit(
    cfg: dict,
    local_backup_dir: Optional[Path] = None,
    require_mounted: bool = True,
) -> int:
    """Immediately prunes local and mounted NAS backup archives to cfg['max_saves_backups']."""
    keep = get_max_saves_backups(cfg)
    removed = 0
    bdir = local_backup_dir or detect_saves_backups_path(cfg)
    if bdir.is_dir():
        before = len(_scan_backup_archives_shallow(bdir))
        _prune_old_backups(bdir, keep=keep)
        removed += max(0, before - len(_scan_backup_archives_shallow(bdir)))
    for s in cfg.get("shares", [])[:1]:
        if s.get("sync_saves") and (not require_mounted or is_net_mounted(share_mountpoint(s))):
            nb_dir = _saves_nas_backups_dir(s)
            if nb_dir.is_dir():
                before = len(_scan_backup_archives_shallow(nb_dir))
                _prune_old_backups(nb_dir, keep=keep)
                removed += max(0, before - len(_scan_backup_archives_shallow(nb_dir)))
    return removed


def delete_saves_backup(cfg: dict, archive_path: str) -> bool:
    arc = Path(archive_path)
    name = arc.name
    deleted = False
    if arc.is_file():
        try:
            arc.unlink()
            deleted = True
        except OSError:
            pass
    bdir = detect_saves_backups_path(cfg)
    cand = bdir / name
    if cand.is_file():
        try:
            cand.unlink(missing_ok=True)
            deleted = True
        except OSError:
            pass
    for s in cfg.get("shares", []):
        if s.get("sync_saves") and is_net_mounted(share_mountpoint(s)):
            nb = _saves_nas_backups_dir(s) / name
            if nb.is_file():
                try:
                    nb.unlink(missing_ok=True)
                    deleted = True
                except OSError:
                    pass
    return deleted


def restore_saves_backup(
    log,
    cfg: dict,
    archive_path: str,
    local_saves_override: Optional[Path] = None,
    local_backup_dir: Optional[Path] = None,
    push_to_nas: bool = True,
    require_mounted: bool = True,
) -> int:
    arc = Path(archive_path)
    if not arc.is_file():
        raise RuntimeError(f"Backup archive not found: {arc}")
    local_saves = local_saves_override or detect_saves_path(cfg)
    local_saves.mkdir(parents=True, exist_ok=True)
    bdir = local_backup_dir or detect_saves_backups_path(cfg, local_saves=local_saves)

    nas_share = None
    for s in cfg.get("shares", []):
        if s.get("sync_saves") and (not require_mounted or is_net_mounted(share_mountpoint(s))):
            nas_share = s
            break
    nas_backups_root = _saves_nas_backups_dir(nas_share) if nas_share else None

    if log:
        log("Pre-restore backup...")
    create_saves_backup(local_saves, nas_backups_root, reason="pre-restore", local_backup_dir=bdir, cfg=cfg)

    restored_paths = []
    now = time.time()
    with tarfile.open(arc, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel_parts = Path(member.name).parts
            if not rel_parts or Path(member.name).is_absolute() or ".." in rel_parts:
                continue
            dst = local_saves.joinpath(*rel_parts)
            if not dst.parent.is_dir():
                dst.parent.mkdir(parents=True, exist_ok=True)
            src_f = tf.extractfile(member)
            if src_f is None:
                continue
            fd, tmp = tempfile.mkstemp(prefix=".emunas_rst_", dir=str(dst.parent))
            tmp_path = Path(tmp)
            try:
                with os.fdopen(fd, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
                os.utime(tmp_path, (now, now))
                os.replace(str(tmp_path), str(dst))
                restored_paths.append((Path(*rel_parts).as_posix(), dst))
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

    if push_to_nas and nas_share is not None:
        nas_saves = _saves_nas_dir(nas_share)
        for rel, loc_dst in restored_paths:
            nas_dst = nas_saves / rel
            try:
                _atomic_copy_file(loc_dst, nas_dst)
            except OSError as e:
                write_log(f"Restore NAS push warning ({rel}): {e}")

    try:
        from .storage import reconcile_all_emulator_profiles
        reconcile_all_emulator_profiles(
            cfg,
            nas_saves_root=_saves_nas_dir(nas_share) if nas_share else None,
            local_saves_override=local_saves,
            log=log,
        )
    except Exception as e:  # noqa: BLE001
        write_log(f"Post-restore profile reconcile notice: {e}")

    return len(restored_paths)
