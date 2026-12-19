"""Emulator AppImage manager: GitHub Releases resolution, atomic download, custom URL/AppImage, cached Flatpak check."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Optional

from .. import APP_TITLE, VERSION
from ..config import MOUNT_BASE, emulation_base_dir, emulators_dir, save_cfg
from ..emulators.base import EmulatorPlugin
from ..system import sh, write_log
from .github_client import fetch_github_json

_FLATPAK_CACHE: tuple[float, set[str]] = (0.0, set())
_FLATPAK_TTL = 30.0


def get_installed_flatpaks(force_refresh: bool = False) -> set[str]:
    """Lists all installed Flatpak app IDs in a single fast call (cached for 30s)."""
    global _FLATPAK_CACHE
    now = time.monotonic()
    if not force_refresh and (now - _FLATPAK_CACHE[0]) < _FLATPAK_TTL:
        return _FLATPAK_CACHE[1]
    apps: set[str] = set()
    if shutil.which("flatpak"):
        r = sh(["flatpak", "list", "--app", "--columns=application"], timeout=6)
        if r.returncode == 0:
            apps = {line.strip() for line in r.stdout.splitlines() if line.strip()}
    _FLATPAK_CACHE = (now, apps)
    return apps


def _normalize_github_repo(raw: str) -> Optional[str]:
    s = raw.strip().rstrip("/")
    m = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git|/releases.*)?$", s, re.I)
    if m:
        return m.group(1)
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", s):
        return s
    return None


def resolve_github_appimage(
    github_repo: str,
    asset_patterns: list[str],
    timeout: float = 10.0,
    ttl_sec: float = 600.0,
) -> tuple[str, str]:
    """Returns (version_tag, download_url) for the matching x86_64 AppImage asset (ETag + 10m TTL cached)."""
    if not github_repo:
        raise RuntimeError("No GitHub repository configured for this emulator; enter a custom URL or choose a local .AppImage.")
    api_url = f"https://api.github.com/repos/{github_repo}/releases/latest"
    data = fetch_github_json(api_url, ttl_sec=ttl_sec, timeout=timeout, use_cache=True)

    tag = (data.get("tag_name") or "").strip() if isinstance(data, dict) else ""
    assets = data.get("assets", []) if isinstance(data, dict) else []
    pats_low = [p.lower() for p in asset_patterns]

    for asset in assets:
        name = (asset.get("name") or "").lower()
        if name.endswith(".appimage") and all(p in name for p in pats_low):
            return tag, asset.get("browser_download_url", "")

    for asset in assets:
        name = (asset.get("name") or "").lower()
        if name.endswith(".appimage") and "arm" not in name and "aarch64" not in name:
            return tag, asset.get("browser_download_url", "")

    raise RuntimeError(f"No compatible x86_64 AppImage found in {github_repo} ({tag}).")


def get_emulator_executable(plugin: EmulatorPlugin, cfg: dict) -> Optional[Path]:
    state = cfg.get("emulators", {}).get(plugin.id, {})
    custom = state.get("appimage_path", "").strip()
    if custom and Path(custom).is_file():
        return Path(custom)
    default_app = emulators_dir(cfg) / plugin.appimage_filename
    if default_app.is_file():
        return default_app
    return None


def is_flatpak_installed(flatpak_id: str, installed_set: Optional[set[str]] = None) -> bool:
    if not flatpak_id:
        return False
    apps = installed_set if installed_set is not None else get_installed_flatpaks()
    return flatpak_id in apps


def is_emulator_installed(plugin: EmulatorPlugin, cfg: dict, flatpak_set: Optional[set[str]] = None) -> tuple[bool, str]:
    """Only reports installed for EmuNAS-managed AppImages (or explicitly configured Flatpaks)."""
    exe = get_emulator_executable(plugin, cfg)
    if exe is not None:
        return True, "appimage"
    emu_mode = cfg.get("emulators", {}).get(plugin.id, {}).get("install_mode", "")
    if emu_mode == "flatpak" and plugin.flatpak_id and is_flatpak_installed(plugin.flatpak_id, installed_set=flatpak_set):
        return True, "flatpak"
    return False, "none"


def launch_emulator(plugin: EmulatorPlugin, cfg: dict) -> None:
    """Launches the installed emulator detached in the background."""
    exe = get_emulator_executable(plugin, cfg)
    if exe is not None:
        env = dict(os.environ)
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        subprocess.Popen([str(exe)], env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    emu_mode = cfg.get("emulators", {}).get(plugin.id, {}).get("install_mode", "")
    if emu_mode == "flatpak" and plugin.flatpak_id and shutil.which("flatpak"):
        subprocess.Popen(["flatpak", "run", plugin.flatpak_id], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    raise RuntimeError(f"{plugin.name} is not installed.")


def uninstall_emulator(plugin: EmulatorPlugin, cfg: dict) -> None:
    """Removes the managed AppImage binary without touching user saves."""
    exe = get_emulator_executable(plugin, cfg)
    if exe is not None and exe.is_file():
        exe.unlink(missing_ok=True)
    default_app = emulators_dir(cfg) / plugin.appimage_filename
    if default_app.is_file():
        default_app.unlink(missing_ok=True)
    st = cfg.setdefault("emulators", {}).setdefault(plugin.id, {})
    st["installed"] = False
    st["install_mode"] = "none"
    st["appimage_path"] = ""
    st["installed_version"] = ""
    save_cfg(cfg)


def apply_flatpak_nas_override(plugin: EmulatorPlugin, cfg: dict) -> bool:
    """Grants Flatpak access to ~/Emulation and /mounts/NAS when Flatpak fallback is used."""
    if not plugin.flatpak_id or not shutil.which("flatpak"):
        return False
    emu_base = str(emulation_base_dir(cfg))
    r = sh([
        "flatpak",
        "override",
        "--user",
        f"--filesystem={emu_base}",
        f"--filesystem={MOUNT_BASE}",
        plugin.flatpak_id,
    ], timeout=10)
    return r.returncode == 0


def install_or_update_emulator(
    log,
    plugin: EmulatorPlugin,
    cfg: dict,
    custom_url: Optional[str] = None,
    local_appimage: Optional[str] = None,
) -> Path:
    dest_dir = emulators_dir(cfg)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dst = dest_dir / plugin.appimage_filename

    version_tag = "custom"
    saved_url = (custom_url or "").strip() or cfg.get("emulators", {}).get(plugin.id, {}).get("custom_url", "").strip()

    if local_appimage:
        src = Path(local_appimage).expanduser()
        if not src.is_file():
            raise RuntimeError(f"File not found: {src}")
        if log:
            log(f"Copying {src.name}...")
        fd, tmp = tempfile.mkstemp(prefix=".emunas_emu_", dir=str(dest_dir))
        os.close(fd)
        tmp_p = Path(tmp)
        try:
            shutil.copyfile(str(src), str(tmp_p))
            os.chmod(tmp_p, 0o755)
            os.replace(str(tmp_p), str(dst))
        except Exception:
            tmp_p.unlink(missing_ok=True)
            raise
    else:
        url = ""
        if saved_url:
            gh_repo = _normalize_github_repo(saved_url)
            if gh_repo:
                if log:
                    log(f"Resolving {gh_repo} release...")
                version_tag, url = resolve_github_appimage(gh_repo, plugin.asset_patterns)
            else:
                url = saved_url
        else:
            if log:
                log(f"Resolving {plugin.name} release...")
            version_tag, url = resolve_github_appimage(plugin.github_repo, plugin.asset_patterns)

        if log:
            log(f"Downloading {plugin.appimage_filename}...")
        req = urllib.request.Request(url, headers={"User-Agent": f"{APP_TITLE}/{VERSION}"})
        fd, tmp = tempfile.mkstemp(prefix=".emunas_dl_", dir=str(dest_dir))
        os.close(fd)
        tmp_p = Path(tmp)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_p, "wb") as out:
                shutil.copyfileobj(resp, out)
            os.chmod(tmp_p, 0o755)
            os.replace(str(tmp_p), str(dst))
        except Exception:
            tmp_p.unlink(missing_ok=True)
            raise

    emus = cfg.setdefault("emulators", {})
    st = emus.setdefault(plugin.id, {})
    st["installed"] = True
    st["install_mode"] = "appimage"
    st["appimage_path"] = str(dst)
    st["installed_version"] = version_tag
    if saved_url:
        st["custom_url"] = saved_url
    save_cfg(cfg)

    # Automatically connect unified save symlinks when an emulator is installed or updated
    try:
        from .storage import link_unified_saves
        link_unified_saves(plugin, cfg)
    except OSError as e:
        write_log(f"Auto save-link warning ({plugin.id}): {e}")

    return dst
