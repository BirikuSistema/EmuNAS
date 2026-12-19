"""Systemd mount/automount units, cached /proc/mounts, symlink management, and EmuDeck migration."""
import concurrent.futures
import datetime
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Optional

from .. import APP_TITLE
from ..config import (
    CRED_FILE,
    DEFAULT_BIOS_SUBDIRS,
    DEFAULT_SAVES_SYNC_INTERVAL,
    ENSURE_SCRIPT,
    ENSURE_TIMER,
    ENSURE_UNIT,
    KNOWN_SYSTEMS,
    MOUNT_BASE,
    NON_CONSOLE_DIRS,
    PKG_FILE,
    SAVES_SYNC_SERVICE,
    SAVES_SYNC_TIMER,
    SYS_DIR,
    UNITS_FILE,
    UNIT_DIR,
    USER_ENV_FILE,
    detect_roms_path,
    fstype,
    get_max_saves_backups,
    get_saves_sync_interval,
    mount_options,
    packages_for,
    protocols_in,
    remote_spec,
    resolve_writable_roms_path,
    share_emulation_nas_base,
    share_mountpoint,
    share_source_dir,
)
from ..system import CONF_DIR, HOME, USER, Root, cifs_installed, ignored_dir, nfs_installed, sh, valid_host, write_log
from .dolphin_places import remove_all_dolphin_places, sync_dolphin_places
from .network import check_nas_ports

_MOUNTS_CACHE: tuple[float, dict[str, str]] = (0.0, {})
_MOUNTS_CACHE_TTL = 1.5


def _unescape_mount(s: str) -> str:
    return s.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def _read_proc_mounts(force: bool = False) -> dict[str, str]:
    global _MOUNTS_CACHE
    now = time.monotonic()
    if not force and (now - _MOUNTS_CACHE[0]) < _MOUNTS_CACHE_TTL:
        return _MOUNTS_CACHE[1]
    mapping: dict[str, str] = {}
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    mapping[_unescape_mount(parts[1])] = parts[2]
    except OSError:
        pass
    _MOUNTS_CACHE = (now, mapping)
    return mapping


def invalidate_mounts_cache() -> None:
    global _MOUNTS_CACHE
    _MOUNTS_CACHE = (0.0, {})


def mounted_fstype(path, force_refresh: bool = False) -> str:
    target = os.path.abspath(str(path))
    return _read_proc_mounts(force=force_refresh).get(target, "")


def is_net_mounted(path, force_refresh: bool = False) -> bool:
    return mounted_fstype(path, force_refresh=force_refresh) in ("nfs", "nfs4", "cifs", "smb3")


def unit_name(path, suffix: str) -> str:
    r = sh(["systemd-escape", "-p", "--suffix=" + suffix, str(path)])
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    return str(path).strip("/").replace("/", "-") + "." + suffix


def unit_enabled(unit: str) -> bool:
    return sh(["systemctl", "is-enabled", unit], timeout=5).returncode == 0


ENSURE_SCRIPT_CONTENT = r"""#!/bin/bash
PKGS=$(cat /etc/nas-roms/packages 2>/dev/null)
[ -z "$PKGS" ] && PKGS="nfs-utils"

has() { [ -x "/usr/bin/$1" ] || [ -x "/usr/sbin/$1" ] || [ -x "/sbin/$1" ] || command -v "$1" >/dev/null 2>&1; }

missing=""
for p in $PKGS; do
    case "$p" in
        nfs-utils)  has mount.nfs  || missing="$missing $p" ;;
        cifs-utils) has mount.cifs || missing="$missing $p" ;;
    esac
done

heal_units_and_links() {
    systemctl daemon-reload >/dev/null 2>&1 || true
    if [ -f /etc/nas-roms/units ]; then
        while IFS= read -r u; do
            [ -z "$u" ] && continue
            systemctl reset-failed "$u" >/dev/null 2>&1 || true
            case "$u" in
                *.automount)
                    systemctl is-enabled "$u" >/dev/null 2>&1 || systemctl enable "$u" >/dev/null 2>&1 || true
                    systemctl is-active "$u" >/dev/null 2>&1 || systemctl restart "$u" >/dev/null 2>&1 || true
                    ;;
            esac
        done < /etc/nas-roms/units
    fi
    if [ -f /etc/systemd/system/nas-roms-saves-sync.timer ]; then
        systemctl is-active nas-roms-saves-sync.timer >/dev/null 2>&1 || systemctl enable --now nas-roms-saves-sync.timer >/dev/null 2>&1 || true
    fi
    if [ -f /etc/nas-roms/user_env ]; then
        . /etc/nas-roms/user_env
        if [ -n "$EMUNAS_USER" ] && [ -n "$EMUNAS_VERIFY_CMD" ]; then
            su - "$EMUNAS_USER" -c "$EMUNAS_VERIFY_CMD" >/dev/null 2>&1 || true
        fi
    fi
}

# Fast path: packages already present — just ensure automount units/links are healthy and exit
if [ -z "$missing" ]; then
    need_heal=0
    if [ -f /etc/nas-roms/units ]; then
        while IFS= read -r u; do
            [ -z "$u" ] && continue
            case "$u" in
                *.automount)
                    if ! systemctl is-active "$u" >/dev/null 2>&1; then
                        need_heal=1
                    fi
                    ;;
                *.mount)
                    if systemctl is-failed "$u" >/dev/null 2>&1; then
                        need_heal=1
                    fi
                    ;;
            esac
        done < /etc/nas-roms/units
    fi
    [ "$need_heal" = 1 ] && heal_units_and_links
    exit 0
fi

# Wait briefly for a usable default route / DNS (Steam Deck Wi-Fi often connects after Gaming Mode loads)
wait_for_net() {
    for i in $(seq 1 12); do
        if ip route show default 2>/dev/null | grep -q '^default'; then
            return 0
        fi
        sleep 2
    done
    return 1
}
wait_for_net || true

if command -v pacman >/dev/null 2>&1; then
    # Remove stale pacman lock if no pacman process is alive
    if [ -f /var/lib/pacman/db.lck ] && ! pgrep -x pacman >/dev/null 2>&1; then
        rm -f /var/lib/pacman/db.lck || true
    fi
    RO_ENABLED=0
    if command -v steamos-readonly >/dev/null 2>&1; then
        steamos-readonly status 2>/dev/null | grep -qi '^enabled' && RO_ENABLED=1
        steamos-readonly disable || true
    fi
    restore_ro() { [ "$RO_ENABLED" = 1 ] && steamos-readonly enable || true; }
    trap restore_ro EXIT
    pacman-key --init
    pacman-key --populate archlinux holo jupiter 2>/dev/null || pacman-key --populate archlinux holo 2>/dev/null || pacman-key --populate archlinux
    installed_ok=0
    for i in $(seq 1 12); do
        if pacman -Sy --noconfirm --needed $missing; then
            installed_ok=1
            break
        fi
        sleep 5
    done
    [ "$installed_ok" = 1 ] || exit 1
elif command -v apt-get >/dev/null 2>&1; then
    apt_pkgs=""
    for p in $missing; do
        case "$p" in
            nfs-utils)  apt_pkgs="$apt_pkgs nfs-common" ;;
            cifs-utils) apt_pkgs="$apt_pkgs cifs-utils" ;;
        esac
    done
    DEBIAN_FRONTEND=noninteractive apt-get update -qq && apt-get install -y $apt_pkgs || exit 1
elif command -v dnf >/dev/null 2>&1; then
    dnf install -y $missing || exit 1
fi

heal_units_and_links
exit 0
"""

ENSURE_UNIT_CONTENT = f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Reinstall nfs-utils/cifs-utils and heal mounts after SteamOS updates
After=local-fs.target network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=no
ExecStart={ENSURE_SCRIPT}
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
"""

ENSURE_TIMER_CONTENT = f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Periodic fast health check / post-update auto-repair for NAS mounts

[Timer]
OnBootSec=30s
OnUnitActiveSec=2min
Persistent=false

[Install]
WantedBy=timers.target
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


def _sync_saves_exec_cmd() -> str:
    launcher = HOME / ".local" / "share" / "nas-roms" / "lanzador.sh"
    if launcher.exists():
        return f'"{launcher}" --sync-saves'
    pyz = HOME / ".local" / "share" / "nas-roms" / "emunas.pyz"
    if pyz.exists():
        return f'"{sys.executable}" "{pyz}" --sync-saves'
    return f'"{sys.executable}" -m emunas --sync-saves'


def _verify_links_exec_cmd() -> str:
    launcher = HOME / ".local" / "share" / "nas-roms" / "lanzador.sh"
    if launcher.exists():
        return f'"{launcher}" --verify-links'
    pyz = HOME / ".local" / "share" / "nas-roms" / "emunas.pyz"
    if pyz.exists():
        return f'"{sys.executable}" "{pyz}" --verify-links'
    return f'"{sys.executable}" -m emunas --verify-links'


def _user_env_content() -> str:
    cmd = _verify_links_exec_cmd().replace('"', '\\"')
    return f'EMUNAS_USER="{USER}"\nEMUNAS_VERIFY_CMD="{cmd}"\n'


def saves_sync_service_content() -> str:
    return f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Periodic saves backup and NAS sync
After=network-online.target

[Service]
Type=oneshot
User={USER}
Environment=HOME={HOME}
ExecStart={_sync_saves_exec_cmd()}
"""


def saves_sync_timer_content(interval_min: int = DEFAULT_SAVES_SYNC_INTERVAL) -> str:
    mins = max(1, min(360, int(interval_min or DEFAULT_SAVES_SYNC_INTERVAL)))
    return f"""# Generated by {APP_TITLE}
[Unit]
Description=EmuNAS: Sync saves every {mins} minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec={mins}min
Persistent=false

[Install]
WantedBy=timers.target
"""


def update_saves_sync_timer(root: Root, cfg: dict) -> int:
    """Writes and restarts nas-roms-saves-sync.timer with the user's configured interval in minutes."""
    mins = get_saves_sync_interval(cfg)
    root.write_file(f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}", saves_sync_service_content())
    root.write_file(f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", saves_sync_timer_content(mins))
    root.run_ok(["systemctl", "daemon-reload"])
    root.run_ok(["systemctl", "enable", "--now", SAVES_SYNC_TIMER])
    root.run_ok(["systemctl", "restart", SAVES_SYNC_TIMER])
    return mins


def ensure_deps(log, root: Root, protocols, force: bool = False):
    pk = packages_for(protocols)
    root.run_ok(["mkdir", "-p", SYS_DIR])
    root.write_file(ENSURE_SCRIPT, ENSURE_SCRIPT_CONTENT, "0755")
    root.write_file(PKG_FILE, " ".join(pk) + "\n")
    root.write_file(USER_ENV_FILE, _user_env_content(), "0644")
    root.write_file(f"{UNIT_DIR}/{ENSURE_UNIT}", ENSURE_UNIT_CONTENT)
    root.write_file(f"{UNIT_DIR}/{ENSURE_TIMER}", ENSURE_TIMER_CONTENT)
    root.run(["systemctl", "daemon-reload"])
    root.run(["systemctl", "enable", ENSURE_UNIT])
    root.run(["systemctl", "enable", "--now", ENSURE_TIMER])
    missing = (not nfs_installed()) or ("smb" in protocols and not cifs_installed())
    if missing or force:
        log(", ".join(pk))
        r = root.run([ENSURE_SCRIPT], timeout=900)
        if r.returncode != 0:
            raise RuntimeError(
                "Could not install required packages. Please check your Internet connection.\n\n"
                + (r.stdout + r.stderr)[-600:]
            )
    if not nfs_installed() or ("smb" in protocols and not cifs_installed()):
        raise RuntimeError("NFS/SMB client utilities are still missing after installation.")


def write_credentials(root: Root, user: str, password: str):
    if "\n" in user or "\n" in password:
        raise RuntimeError("Username and password cannot contain newline characters.")
    root.write_file(CRED_FILE, f"username={user}\npassword={password}\n", "0600")


def discover_nas_systems(src_dir: Path, fallback_systems: Optional[list] = None) -> list[str]:
    found = []
    if src_dir.is_dir():
        try:
            for e in sorted(os.scandir(src_dir), key=lambda x: x.name.lower()):
                if (
                    e.is_dir(follow_symlinks=False)
                    and not ignored_dir(e.name)
                    and e.name.lower() not in NON_CONSOLE_DIRS
                ):
                    found.append(e.name)
        except OSError:
            pass
    return found if found else list(fallback_systems or [])


def guess_best_roms_subdir(tree: dict) -> str:
    if not tree:
        return ""
    keys = list(tree.keys())
    for k in keys:
        if k.lower() == "roms" or k.lower().endswith("/roms"):
            if any(n.lower() not in NON_CONSOLE_DIRS for n in tree.get(k, [])):
                return k
    if any(n.lower() in KNOWN_SYSTEMS for n in tree.get(".", [])):
        return ""
    best = max(keys, key=lambda k: sum(n.lower() in KNOWN_SYSTEMS for n in tree.get(k, [])))
    if sum(n.lower() in KNOWN_SYSTEMS for n in tree.get(best, [])) > 0:
        return "" if best == "." else best
    if "roms" in tree:
        return "roms"
    return ""


DEFAULT_EMUNAS_SYSTEMS = [
    "switch",
    "switch2",
    "psx",
    "ps2",
    "ps3",
    "ps4",
    "gc",
    "wii",
    "wiiu",
    "xbox",
    "xbox360",
]


def prepare_emulation_workspace(log, cfg: dict, init_mode: str = "import_existing") -> None:
    """Prepares ~/Emulation according to user choice: import_existing, backup_fresh, or clean_fresh."""
    if init_mode not in ("import_existing", "backup_fresh", "clean_fresh"):
        return
    if init_mode == "import_existing":
        return

    roms = Path(cfg.get("roms_path") or detect_roms_path()).expanduser()
    emu_base = roms.parent
    if not emu_base.is_dir():
        return

    for rec in list(cfg.get("links", [])):
        undo_link(rec, log)
    cfg["links"] = []

    if init_mode == "backup_fresh":
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = emu_base.parent / f"{emu_base.name}_backup_{stamp}"
        if log:
            log(f"Backup -> {backup_dir.name}")
        shutil.move(str(emu_base), str(backup_dir))
        emu_base.mkdir(parents=True, exist_ok=True)
        roms.mkdir(parents=True, exist_ok=True)
    elif init_mode == "clean_fresh":
        if log:
            log(f"Cleaning {emu_base}...")
        for sub in ("roms", "bios", "saves", "downloaded_media", "storage", "roms_backup_nas"):
            p = emu_base / sub
            if p.is_symlink():
                p.unlink(missing_ok=True)
            elif p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
        roms.mkdir(parents=True, exist_ok=True)


def ensure_bios_subfolders(base_bios_dir: Path) -> None:
    """Creates organized per-system subfolders inside bios/."""
    for sub in DEFAULT_BIOS_SUBDIRS:
        try:
            (base_bios_dir / sub).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


def ensure_nas_roms_structure(
    log,
    s: dict,
    local_roms: Optional[Path] = None,
    seed_local: bool = False,
    extra_systems: Optional[list[str]] = None,
) -> list[str]:
    """Ensures roms/ (with console subfolders) and bios/ subfolders exist on the single RW NAS share."""
    if s.get("sync_bios"):
        ensure_bios_subfolders(share_emulation_nas_base(s) / "bios")
    src = share_source_dir(s)
    try:
        src.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        write_log(f"Could not create NAS roms dir {src}: {e}")
        return []

    existing = discover_nas_systems(src)
    created: list[str] = []

    if not existing:
        # Empty NAS roms folder: create default console folders (+ any existing local console folders if importing)
        to_create = list(DEFAULT_EMUNAS_SYSTEMS)
        if seed_local and local_roms and local_roms.is_dir():
            try:
                for e in os.scandir(local_roms):
                    if e.is_dir(follow_symlinks=False) and not ignored_dir(e.name) and e.name.lower() not in NON_CONSOLE_DIRS:
                        if e.name not in to_create:
                            to_create.append(e.name)
            except OSError:
                pass
    else:
        to_create = []

    for extra_sys in (extra_systems or []):
        clean = str(extra_sys or "").strip()
        if clean and clean.lower() not in NON_CONSOLE_DIRS and clean not in existing and clean not in to_create:
            to_create.append(clean)

    for sys_name in to_create:
        try:
            (src / sys_name).mkdir(parents=True, exist_ok=True)
            created.append(sys_name)
        except OSError:
            pass
    if created and log:
        log(f"roms/ ({len(created)} systems)")
    return created if created else existing


def plan_links(cfg: dict, allow_scan: bool = True) -> dict[str, dict]:
    roms = Path(cfg["roms_path"] or detect_roms_path()).expanduser()
    backup_root = roms.parent / "roms_backup_nas"
    plan, owner = {}, {}
    shares = [s for s in cfg.get("shares", []) if s][:1]

    for s in shares:
        src = share_source_dir(s)
        emu_base = share_emulation_nas_base(s)
        items = [(roms, src, backup_root / "_roms", "folder", f"{s['name']} (ROMs)", True)]
        if s.get("sync_bios"):
            items.append((roms.parent / "bios", emu_base / "bios", backup_root / "_bios", "folder", f"{s['name']} (BIOS)", True))
        if s.get("sync_media"):
            items.append((roms.parent / "downloaded_media", emu_base / "downloaded_media", backup_root / "_downloaded_media", "folder", f"{s['name']} (Media)", True))
        for link, target, backup, kind, label, seed in items:
            if str(link) in plan:
                raise RuntimeError(f"«{link.name}» is duplicated in «{owner[str(link)]}» and «{s['name']}».")
            plan[str(link)] = {
                "link": str(link),
                "target": str(target),
                "backup": str(backup),
                "kind": kind,
                "label": label,
                "seed_to_nas": seed,
            }
            owner[str(link)] = s["name"]
    return plan


def _is_nas_symlink(p: Path) -> bool:
    if not p.is_symlink():
        return False
    try:
        target = os.readlink(p)
        return str(MOUNT_BASE) in target or "/mounts/NAS/" in target
    except OSError:
        return False


def undo_link(rec: dict, log=None):
    link = Path(rec["link"])
    b = Path(rec["backup"])
    try:
        if _is_nas_symlink(b):
            b.unlink(missing_ok=True)
        if link.is_symlink() and (os.readlink(link) == rec["target"] or _is_nas_symlink(link)):
            link.unlink()
            if b.exists() or b.is_symlink():
                shutil.move(str(b), str(link))
            elif rec.get("kind") == "system":
                link.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        write_log(f"undo_link warning ({link}): {e}")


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


def _seed_local_dir_to_nas(local_dir: Path, nas_dir: Path, log):
    from .saves import _atomic_copy_file, _walk_saves_files

    try:
        nas_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        write_log(f"Seed skipped (cannot create {nas_dir}): {e}")
        return
    if not local_dir.is_dir() or local_dir.is_symlink():
        return
    files = _walk_saves_files(local_dir)
    copied = 0
    for rel, src_file in files.items():
        dst_file = nas_dir / rel
        if not dst_file.exists():
            try:
                _atomic_copy_file(src_file, dst_file)
                copied += 1
            except OSError as e:
                write_log(f"Seed warning for {rel}: {e}")
    if copied and log:
        log(f"{nas_dir.name} (+{copied})")


def apply_links(log, cfg: dict) -> list[str]:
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
            if link.is_symlink():
                if os.readlink(link) == rec["target"]:
                    records.append(old.get(path, rec))
                    continue
                link.unlink()
            elif link.exists():
                if rec.get("seed_to_nas"):
                    _seed_local_dir_to_nas(link, target, log)
                else:
                    _preserve_emudeck_metadata(link, target)
                is_empty_dir = link.is_dir() and not link.is_symlink() and not any(link.iterdir())
                if is_empty_dir:
                    link.rmdir()
                else:
                    b = Path(rec["backup"])
                    if _is_nas_symlink(b):
                        b.unlink(missing_ok=True)
                    if b.exists() or b.is_symlink():
                        b = b.with_name(f"{b.name}.{stamp}")
                        rec["backup"] = str(b)
                    b.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(link), str(b))
            elif rec.get("seed_to_nas") and not target.exists():
                try:
                    target.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            link.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(rec["target"], link)
            records.append(rec)
        except OSError as e:
            errors.append(f"{link.name}: {e}")
    cfg["links"] = records
    return errors


def check_symlinks(path: Path):
    test = path / f".emunas_test_{os.getpid()}"
    try:
        path.mkdir(parents=True, exist_ok=True)
        if test.is_symlink() or test.exists():
            test.unlink(missing_ok=True)
        os.symlink("/tmp", test)
        test.unlink(missing_ok=True)
    except PermissionError as e:
        raise RuntimeError(
            f"Sin permisos de escritura en «{path}» ({e}). "
            "Elige una carpeta dentro de tu usuario o tarjeta SD con permisos de escritura."
        ) from e
    except OSError as e:
        raise RuntimeError(
            f"The filesystem at {path} does not support symbolic links ({e}). "
            "Format the SD card to ext4 in SteamOS or use internal storage."
        ) from e


def detect_emudeck_migration(cfg: dict, settings_files=None) -> Optional[str]:
    from ..config import _can_write_and_symlink_dir, read_emudeck_settings_roms_path

    if not cfg.get("shares"):
        return None
    cur = (cfg.get("roms_path") or "").strip()
    if not cur:
        return None
    detected = read_emudeck_settings_roms_path(settings_files=settings_files)
    if not detected:
        return None
    if os.path.realpath(cur) == os.path.realpath(detected):
        return None
    ignored = (cfg.get("ignored_migration_path") or "").strip()
    if ignored and os.path.realpath(ignored) == os.path.realpath(detected):
        return None
    if not _can_write_and_symlink_dir(Path(detected)):
        return None
    return detected


def migrate_emudeck_installation(log, cfg: dict, new_roms_path: str) -> dict:
    from ..config import save_cfg
    from .saves import _atomic_copy_file, _prune_old_backups

    new_roms = Path(new_roms_path).expanduser()
    check_symlinks(new_roms)
    old_roms = Path(cfg.get("roms_path") or detect_roms_path()).expanduser()
    if os.path.realpath(str(old_roms)) == os.path.realpath(str(new_roms)):
        cfg["roms_path"] = str(new_roms)
        save_cfg(cfg)
        return {"roms_path": str(new_roms), "errors": []}

    log(str(new_roms))
    for rec in list(cfg.get("links", [])):
        undo_link(rec, log)
    cfg["links"] = []

    old_emu = old_roms.parent
    new_emu = new_roms.parent
    new_emu.mkdir(parents=True, exist_ok=True)

    old_baks = old_emu / "saves_backups"
    new_baks = new_emu / "saves_backups"
    try:
        if old_baks.is_dir() and os.path.realpath(str(old_baks)) != os.path.realpath(str(new_baks)):
            new_baks.mkdir(parents=True, exist_ok=True)
            for e in os.scandir(old_baks):
                if e.is_file() and e.name.startswith("saves_") and e.name.endswith(".tar.gz"):
                    dst = new_baks / e.name
                    if not dst.exists():
                        _atomic_copy_file(Path(e.path), dst)
                        Path(e.path).unlink(missing_ok=True)
            _prune_old_backups(new_baks, keep=get_max_saves_backups(cfg))
    except OSError as e:
        write_log(f"Migration backup copy warning: {e}")

    cfg["roms_path"] = str(new_roms)
    cfg.pop("ignored_migration_path", None)
    errors = apply_links(log, cfg)
    ensure_bios_subfolders(new_emu / "bios")
    save_cfg(cfg)
    return {"roms_path": str(new_roms), "errors": errors}


def stop_units(root: Root, units: list[str]):
    autos = [u for u in units if u.endswith(".automount")]
    mounts = [u for u in units if u.endswith(".mount")]
    if autos:
        root.run(["systemctl", "disable", "--now"] + autos)
    if mounts:
        root.run(["systemctl", "stop"] + mounts)


def trigger_and_verify_mount(s: dict, timeout_sec: int = 20, require_subdir: bool = False) -> bool:
    """Triggers systemd.automount by entering the mountpoint (os.scandir(mp)) and verifies network mount."""
    mp = share_mountpoint(s)
    src = share_source_dir(s)
    invalidate_mounts_cache()
    if not is_net_mounted(mp, force_refresh=True):
        def _touch():
            try:
                with os.scandir(mp):
                    pass
            except OSError:
                try:
                    os.listdir(mp)
                except OSError:
                    pass

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            fut = ex.submit(_touch)
            try:
                fut.result(timeout=timeout_sec)
            except Exception:
                pass

        for _ in range(12):
            if is_net_mounted(mp, force_refresh=True):
                break
            time.sleep(0.25)
            try:
                with os.scandir(mp):
                    pass
            except OSError:
                pass

    mounted = is_net_mounted(mp, force_refresh=True)
    if not mounted:
        return False
    return src.is_dir() if require_subdir else True


def apply_config(
    log,
    root: Root,
    cfg: dict,
    smb_password: Optional[str] = None,
    force_deps: bool = False,
    initial_saves_directions: Optional[dict] = None,
    init_mode: str = "import_existing",
) -> dict:
    from ..config import save_cfg
    from .saves import sync_saves_for_share

    cfg["roms_path"] = resolve_writable_roms_path(cfg)
    prepare_emulation_workspace(log, cfg, init_mode=init_mode)
    shares = [s for s in cfg.get("shares", []) if s][:1]
    cfg["shares"] = shares
    if shares and not valid_host(cfg["nas_ip"]):
        raise RuntimeError("Invalid NAS IP or hostname.")
    local_roms = Path(cfg["roms_path"]).expanduser()
    emu_base = local_roms.parent
    if shares:
        check_symlinks(emu_base)
    # Always ensure core local Emulation directories exist
    for sub in ("emulators", "saves", "saves_backups", "storage"):
        (emu_base / sub).mkdir(parents=True, exist_ok=True)
    plan_links(cfg, allow_scan=False)

    protos = protocols_in(cfg)
    ensure_deps(log, root, protos, force=force_deps)

    guest_smb = not bool(cfg.get("smb_user", "").strip())
    if "smb" in protos and not guest_smb:
        if smb_password:
            write_credentials(root, cfg["smb_user"], smb_password)
            cfg["smb_password_saved"] = True
        elif root.run(["test", "-f", CRED_FILE]).returncode != 0:
            raise RuntimeError("Missing SMB password.")

    log("systemd")
    root.run(["systemctl", "disable", "--now", "nas-roms-ensure-nfs.service"])
    root.run(["rm", "-f", f"{UNIT_DIR}/nas-roms-ensure-nfs.service", f"{SYS_DIR}/ensure-nfs.sh"])

    old_units = list(cfg.get("installed_units", []))
    stop_units(root, old_units)
    for s in shares:
        mp = share_mountpoint(s)
        if is_net_mounted(mp, force_refresh=True):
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

    has_saves_sync = any(s.get("sync_saves") for s in shares)
    if has_saves_sync:
        root.write_file(f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}", saves_sync_service_content())
        root.write_file(f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", saves_sync_timer_content(get_saves_sync_interval(cfg)))
    else:
        root.run(["systemctl", "disable", "--now", SAVES_SYNC_TIMER, SAVES_SYNC_SERVICE])
        root.run(["rm", "-f", f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}"])

    root.write_file(UNITS_FILE, ("\n".join(new_units) + "\n") if new_units else "", "0644")
    root.write_file(USER_ENV_FILE, _user_env_content(), "0644")

    root.run_ok(["systemctl", "daemon-reload"])
    for u in new_units:
        if u.endswith(".automount"):
            root.run_ok(["systemctl", "enable", "--now", u])
    if has_saves_sync:
        root.run_ok(["systemctl", "enable", "--now", SAVES_SYNC_TIMER])
    cfg["installed_units"] = new_units

    extra_systems = [str(c.get("system", "")).strip() for c in cfg.get("custom_emulators", []) if isinstance(c, dict) and c.get("system")]
    results = []
    for s in shares:
        log(s["name"])
        ok = trigger_and_verify_mount(s, timeout_sec=25, require_subdir=False)
        results.append((s["name"], ok))
        if ok:
            ensure_nas_roms_structure(
                log,
                s,
                local_roms=local_roms,
                seed_local=(init_mode == "import_existing"),
                extra_systems=extra_systems,
            )

    errors = apply_links(log, cfg)
    ensure_bios_subfolders(emu_base / "bios")
    mounted_map = dict(results)
    for s in shares:
        if s.get("sync_saves") and mounted_map.get(s["name"]):
            direction = (initial_saves_directions or {}).get(s["id"]) or s.get("initial_saves_direction") or "auto"
            try:
                sync_saves_for_share(
                    log,
                    cfg,
                    s,
                    force_backup=not bool(s.get("saves_initialized")),
                    direction=direction,
                )
                s["saves_initialized"] = True
                s.pop("initial_saves_direction", None)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{s['name']} (saves): {e}")

    sync_dolphin_places(cfg)
    save_cfg(cfg)
    return {"results": results, "errors": errors}


def repair(log, root: Root, cfg: dict) -> dict:
    return apply_config(log, root, cfg, None, force_deps=True)


def uninstall(log, root: Root, cfg: dict, purge_app: bool = False) -> bool:
    from ..config import save_cfg

    for rec in cfg.get("links", []):
        undo_link(rec, log)
    cfg["links"] = []
    remove_all_dolphin_places()
    stop_units(root, cfg.get("installed_units", []))
    root.run(["systemctl", "disable", "--now", SAVES_SYNC_TIMER, SAVES_SYNC_SERVICE, ENSURE_TIMER, ENSURE_UNIT])
    for u in cfg.get("installed_units", []):
        root.run(["rm", "-f", f"{UNIT_DIR}/{u}"])
    root.run(["rm", "-f", f"{UNIT_DIR}/{SAVES_SYNC_TIMER}", f"{UNIT_DIR}/{SAVES_SYNC_SERVICE}", f"{UNIT_DIR}/{ENSURE_TIMER}", f"{UNIT_DIR}/{ENSURE_UNIT}"])
    root.run(["systemctl", "daemon-reload"])
    root.run(["rm", "-rf", SYS_DIR])
    cfg["installed_units"] = []
    if purge_app:
        apps_dir = HOME / ".local" / "share" / "applications"
        for p in (apps_dir / "emunas.desktop", apps_dir / "nas-roms.desktop"):
            p.unlink(missing_ok=True)
        shutil.rmtree(CONF_DIR, ignore_errors=True)
        shutil.rmtree(HOME / ".local" / "share" / "nas-roms", ignore_errors=True)
    else:
        cfg["shares"] = []
        save_cfg(cfg)
    return purge_app


def get_status(log, cfg: dict) -> dict:
    """Side-effect-free status query with parallel mount verification."""
    protos = protocols_in(cfg)
    st: dict = {
        "nfs": nfs_installed(),
        "cifs": cifs_installed(),
        "protocols": protos,
        "nas": None,
        "shares": {},
        "deps_missing": ("nfs" in protos and not nfs_installed()) or ("smb" in protos and not cifs_installed()),
        "migration_target": detect_emudeck_migration(cfg),
        "autosync_active": unit_enabled(SAVES_SYNC_TIMER),
    }
    shares = cfg.get("shares", [])
    host = cfg.get("nas_ip", "").strip()
    if shares and valid_host(host):
        nfs_ok, smb_ok = check_nas_ports(host, timeout=1.0)
        st["nas"] = nfs_ok or smb_ok

    installed = set(cfg.get("installed_units", []))
    invalidate_mounts_cache()

    def _check_share(s: dict):
        mp = share_mountpoint(s)
        au = unit_name(mp, "automount")
        applied = au in installed or Path(f"{UNIT_DIR}/{au}").exists()
        mounted = is_net_mounted(mp)
        if applied and st["nas"] and not mounted:
            mounted = trigger_and_verify_mount(s, timeout_sec=10)
        return s["id"], {"applied": applied, "mounted": mounted}

    if shares:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(shares))) as ex:
            for sid, info in ex.map(_check_share, shares):
                st["shares"][sid] = info
    return st
