"""Concurrent network scanning (2049+445), share discovery, and share probing with version caching."""
import concurrent.futures
import copy
import ipaddress
import os
import re
import shutil
import socket
from pathlib import Path
from typing import Optional

from ..config import (
    CRED_FILE,
    KNOWN_SYSTEMS,
    MOUNT_BASE,
    NFS_VERSIONS,
    PROTO_LABEL,
    SMB_VERSIONS,
    fstype,
    mount_options,
    protocols_in,
    remote_spec,
)
from ..system import Root, ignored_dir, local_ip, sh, valid_ip


def port_open(host: str, port: int, timeout: float = 0.7) -> bool:
    try:
        with socket.create_connection((host.strip(), port), timeout=timeout):
            return True
    except OSError:
        return False


def check_nas_ports(host: str, timeout: float = 1.0) -> tuple[bool, bool]:
    """Concurrently checks NFS (2049) and SMB (445) ports on the NAS."""
    h = host.strip()
    if not h:
        return False, False
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_nfs = ex.submit(port_open, h, 2049, timeout)
        f_smb = ex.submit(port_open, h, 445, timeout)
        return f_nfs.result(), f_smb.result()


def friendly_error(err: str, proto: str, steam_ip: str = "", lang: str = "es") -> str:
    low = (err or "").lower()
    if "permission denied" in low or "access denied" in low:
        if lang == "es":
            hint = f" (añade {steam_ip} en permisos NFS del NAS)" if (proto == "nfs" and steam_ip) else ""
            return f"Permiso denegado por el NAS{hint}.\nDetalle: {err}"
        hint = f" (allow {steam_ip} in your NAS NFS permissions)" if (proto == "nfs" and steam_ip) else ""
        return f"Permission denied by the NAS{hint}.\nDetails: {err}"
    if "connection refused" in low or "timed out" in low or "no route" in low:
        return (
            f"No se pudo conectar al NAS ({PROTO_LABEL.get(proto, proto)}).\nComprueba que el NAS está encendido y el servicio habilitado.\nDetalle: {err}"
            if lang == "es"
            else f"Could not connect to the NAS ({PROTO_LABEL.get(proto, proto)}).\nCheck that the NAS is powered on and the service is enabled.\nDetails: {err}"
        )
    if "logon failure" in low or "nt_status_logon_failure" in low or "bad user" in low:
        return (
            f"Usuario o contraseña SMB incorrectos.\nDetalle: {err}"
            if lang == "es"
            else f"Incorrect SMB username or password.\nDetails: {err}"
        )
    return err or ("Error desconocido de red." if lang == "es" else "Unknown network error.")


def scan_network(log, steam_ip: str = "") -> list[dict]:
    base_ip = steam_ip if valid_ip(steam_ip or "") else local_ip()
    if not base_ip:
        raise RuntimeError("Could not detect local network IP.")
    net = ipaddress.IPv4Network(f"{base_ip}/24", strict=False)
    log(f"{net}")

    def probe(ip):
        ip_str = str(ip)
        if ip_str == base_ip:
            return None
        nfs = port_open(ip_str, 2049, 0.45)
        smb = port_open(ip_str, 445, 0.45)
        return (ip_str, nfs, smb) if (nfs or smb) else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        found = [r for r in ex.map(probe, net.hosts()) if r]

    def resolve_name(ip_str):
        try:
            return socket.gethostbyaddr(ip_str)[0]
        except OSError:
            return ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        names = list(ex.map(resolve_name, [f[0] for f in found]))
    return [{"ip": f[0], "nfs": f[1], "smb": f[2], "host": n} for f, n in zip(found, names)]


def _parse_showmount_line(line: str) -> str:
    line = line.strip()
    if not line:
        return ""
    m = re.match(r"^(/.*?)\s+(?:\S+|\*)\s*$", line)
    return m.group(1).strip() if m else line.split()[0]


def list_nfs_exports(log, root: Root, nas_ip: str, ensure_deps_fn=None, is_net_mounted_fn=None) -> list[str]:
    nas = nas_ip.strip()
    if ensure_deps_fn:
        ensure_deps_fn(log, root, {"nfs"})
    showmount = shutil.which("showmount") or ("/usr/sbin/showmount" if os.path.exists("/usr/sbin/showmount") else "showmount")
    log(nas)
    r = sh([showmount, "-e", "--no-headers", nas], timeout=15)
    exports = [_parse_showmount_line(l) for l in r.stdout.splitlines() if _parse_showmount_line(l)]
    if exports:
        return exports

    mp = MOUNT_BASE / ".explorar_root"
    mp.mkdir(parents=True, exist_ok=True)
    if is_net_mounted_fn and is_net_mounted_fn(mp):
        root.run(["umount", "-l", str(mp)])
    for v in ("4.2", "4.1", "4"):
        rm = root.run(["mount", "-t", "nfs", "-o", f"ro,soft,timeo=80,retrans=2,vers={v},retry=0", f"{nas}:/", str(mp)], timeout=20)
        if rm.returncode == 0:
            try:
                found = []
                for e in sorted(os.scandir(mp), key=lambda x: x.name.lower()):
                    if e.is_dir(follow_symlinks=False) and not ignored_dir(e.name):
                        found.append("/" + e.name)
                        if re.match(r"^(volume\d+|export|share|mnt)$", e.name, re.I):
                            try:
                                for sub in sorted(os.scandir(e.path), key=lambda x: x.name.lower()):
                                    if sub.is_dir(follow_symlinks=False) and not ignored_dir(sub.name):
                                        found.append(f"/{e.name}/{sub.name}")
                            except OSError:
                                pass
                if found:
                    return found
            finally:
                root.run(["umount", "-l", str(mp)])
                try:
                    mp.rmdir()
                except OSError:
                    pass

    raise RuntimeError(
        "The NAS did not return an automatic share list.\n"
        "Please enter the path manually (e.g. /volume1/Emulation on Synology/UGREEN or /Emulation on QNAP)."
    )


def list_smb_shares(log, nas_ip: str, user: str, password: str, lang: str = "es") -> list[str]:
    nas = nas_ip.strip()
    if not shutil.which("smbclient"):
        raise RuntimeError(
            "Escribe directamente el nombre de la carpeta compartida (ej. Emulation)."
            if lang == "es"
            else "Type the shared folder name directly (e.g. Emulation)."
        )
    env = dict(os.environ, PASSWD=password or "")
    cmd = ["smbclient", "-g", "-L", f"//{nas}"] + (["-U", user] if user else ["-N"])
    r = sh(cmd, timeout=20, env=env)
    shares = [l.split("|")[1] for l in r.stdout.splitlines() if l.startswith("Disk|")]
    if not shares:
        raise RuntimeError(friendly_error(r.stdout + r.stderr, "smb", "", lang))
    return [s for s in shares if not s.endswith("$")]


def scan_tree(base: Path, max_entries: int = 300) -> dict[str, list[str]]:
    """Scans up to 2 directory levels, skipping children of folders that already contain console names."""
    tree: dict[str, list[str]] = {}

    def subdirs(p: Path) -> list[str]:
        try:
            return sorted(
                (e.name for e in os.scandir(p) if e.is_dir(follow_symlinks=False) and not ignored_dir(e.name)),
                key=str.lower,
            )
        except OSError:
            return []

    tree["."] = subdirs(base)
    if sum(n.lower() in KNOWN_SYSTEMS for n in tree["."]) >= 2:
        return tree

    count = 0
    for d1 in tree["."]:
        tree[d1] = subdirs(base / d1)
        if sum(n.lower() in KNOWN_SYSTEMS for n in tree[d1]) >= 2 or len(tree[d1]) > 40:
            continue
        for d2 in tree[d1]:
            count += 1
            if count > max_entries:
                return tree
            tree[f"{d1}/{d2}"] = subdirs(base / d1 / d2)
    return tree


def _nfs_path_candidates(raw_remote: str) -> list[str]:
    r = raw_remote.strip().rstrip("/")
    if not r.startswith("/"):
        r = "/" + r
    cands = [r]
    m = re.match(r"^/(?:volume\d+|export|share|mnt/[^/]+)/(.+)$", r)
    if m:
        short = "/" + m.group(1).lstrip("/")
        if short not in cands:
            cands.append(short)
    else:
        bare = r.lstrip("/")
        for prefix in ("/volume1", "/export", "/share"):
            alt = f"{prefix}/{bare}"
            if alt not in cands:
                cands.append(alt)
    return cands


def probe_share(
    log,
    root: Root,
    cfg: dict,
    share: dict,
    smb_password: str,
    ensure_deps_fn=None,
    write_credentials_fn=None,
    is_net_mounted_fn=None,
) -> dict:
    lang = cfg.get("lang", "es")
    nas = cfg["nas_ip"].strip()
    if ensure_deps_fn:
        ensure_deps_fn(log, root, protocols_in(cfg) | {share["protocol"]})
    port = 2049 if share["protocol"] == "nfs" else 445
    if not port_open(nas, port, 2.0):
        raise RuntimeError(friendly_error("connection refused", share["protocol"], cfg.get("steam_ip", ""), lang))

    guest_smb = False
    wrote_creds = False
    if share["protocol"] == "smb":
        if not cfg.get("smb_user"):
            guest_smb = True
        elif smb_password:
            if write_credentials_fn:
                write_credentials_fn(root, cfg["smb_user"], smb_password)
            wrote_creds = True
        elif root.run(["test", "-f", CRED_FILE]).returncode != 0:
            raise RuntimeError("Missing SMB password." if lang != "es" else "Introduce la contraseña SMB de tu NAS.")

    mp = MOUNT_BASE / ".explorar"
    mp.mkdir(parents=True, exist_ok=True)
    if is_net_mounted_fn and is_net_mounted_fn(mp):
        root.run(["umount", "-l", str(mp)])

    raw_remote = share["remote"].strip().rstrip("/")
    path_candidates = _nfs_path_candidates(raw_remote) if share["protocol"] == "nfs" else [raw_remote]
    base_versions = NFS_VERSIONS if share["protocol"] == "nfs" else SMB_VERSIONS

    # Version cache: try previously working version first
    cached_v = share.get("vers")
    versions = [cached_v] + [v for v in base_versions if v != cached_v] if cached_v in base_versions else list(base_versions)

    used_vers: Optional[str] = None
    used_path: Optional[str] = None
    last_err = ""

    for cand_path in path_candidates:
        test_share = copy.deepcopy(share)
        test_share["remote"] = cand_path
        spec = remote_spec(nas, test_share)

        for v in versions:
            ver_desc = f"v{v}" if v else "auto"
            log(f"{spec} ({PROTO_LABEL[share['protocol']]} {ver_desc})")
            opts = mount_options(test_share, v, probe=True, guest_smb=guest_smb)
            r = root.run(["mount", "-t", fstype(share), "-o", opts, spec, str(mp)], timeout=40)
            if r.returncode == 0:
                used_vers = v
                used_path = cand_path
                break
            last_err = (r.stderr or r.stdout).strip()
        if used_vers is not None:
            break

    if used_vers is None:
        raise RuntimeError(friendly_error(last_err, share["protocol"], cfg.get("steam_ip", ""), lang))

    try:
        if not os.access(mp, os.R_OK | os.X_OK):
            raise RuntimeError(friendly_error("permission denied", share["protocol"], cfg.get("steam_ip", ""), lang))
        tree = scan_tree(mp)
    finally:
        root.run(["umount", "-l", str(mp)])
        try:
            mp.rmdir()
        except OSError:
            pass

    return {"vers": used_vers, "remote": used_path, "tree": tree, "wrote_creds": wrote_creds}
