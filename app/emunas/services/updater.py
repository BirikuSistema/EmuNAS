"""Self-updater for EmuNAS (AppImage + Python zipapp/package)."""
import json
import os
import platform
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from .. import APP_TITLE, GITHUB_RAW_PY_URL, GITHUB_RAW_PYZ_URL, GITHUB_RELEASE_API, GITHUB_REPO, VERSION
from ..config import APPIMAGE_PATH_FILE
from ..system import HOME, write_log
from .github_client import fetch_github_json


def parse_version(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _http_get_bytes(url: str, timeout: float = 8.0, headers: Optional[dict] = None) -> bytes:
    hdrs = {"User-Agent": f"{APP_TITLE}/{VERSION}"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_for_updates(
    log=None,
    timeout: float = 6.0,
    release_api_url: str = GITHUB_RELEASE_API,
    raw_py_url: str = GITHUB_RAW_PY_URL,
    ttl_sec: float = 0.0,
    use_cache: bool = True,
) -> dict:
    rel_ver, rel_notes, appimage_url, pyz_url, rel_script_url = "", "", "", "", ""
    raw_ver = ""
    errs = []

    if release_api_url:
        try:
            if release_api_url == GITHUB_RELEASE_API and use_cache:
                data = fetch_github_json(release_api_url, ttl_sec=ttl_sec, timeout=timeout, use_cache=True)
            else:
                raw_json = _http_get_bytes(
                    release_api_url,
                    timeout=timeout,
                    headers={"Accept": "application/vnd.github+json"},
                )
                data = json.loads(raw_json.decode("utf-8"))
            tag = (data.get("tag_name") or "").strip() if isinstance(data, dict) else ""
            rel_ver = tag.lstrip("vV")
            rel_notes = (data.get("body") or "").strip() if isinstance(data, dict) else ""
            for asset in (data.get("assets", []) if isinstance(data, dict) else []):
                name = asset.get("name", "")
                if name == "EmuNAS-x86_64.AppImage":
                    appimage_url = asset.get("browser_download_url", "")
                elif name == "emunas.pyz":
                    pyz_url = asset.get("browser_download_url", "")
            if tag:
                rel_script_url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{tag}/app/emunas/__init__.py"
        except (OSError, ValueError, RuntimeError, urllib.error.URLError) as e:
            errs.append(str(e))

    # Only fall back to raw __init__.py if the GitHub Releases API failed or returned no version
    if not rel_ver and raw_py_url:
        try:
            raw_txt = _http_get_bytes(raw_py_url, timeout=timeout).decode("utf-8", errors="replace")
            m = re.search(r'(?m)^VERSION\s*=\s*["\']([^"\']+)["\']', raw_txt)
            if m:
                raw_ver = m.group(1).strip()
        except (OSError, urllib.error.URLError) as e:
            errs.append(str(e))

    if not rel_ver and not raw_ver:
        raise RuntimeError("; ".join(errs) or "Could not reach GitHub.")

    if rel_ver:
        latest_ver = rel_ver
        script_url = rel_script_url or raw_py_url
    else:
        latest_ver = raw_ver
        script_url = raw_py_url
        appimage_url = ""
        rel_notes = ""

    return {
        "current": VERSION,
        "latest": latest_ver,
        "available": parse_version(latest_ver) > parse_version(VERSION),
        "appimage_url": appimage_url,
        "pyz_url": pyz_url or GITHUB_RAW_PYZ_URL,
        "script_url": script_url,
        "notes": rel_notes,
    }


def _check_updates_silent(log=None) -> Optional[dict]:
    try:
        # Always validate via ETag (If-None-Match): 304 Not Modified consumes zero GitHub API quota
        # while ensuring newly published releases are detected immediately on startup.
        return check_for_updates(log=log, timeout=4.0, ttl_sec=0.0, use_cache=True)
    except Exception:  # noqa: BLE001
        return None


def _atomic_write_bytes(dst: Path, data: bytes, mode: int = 0o755):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".emunas_upd_", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        tmp_path.write_bytes(data)
        os.chmod(tmp_path, mode)
        os.replace(str(tmp_path), str(dst))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def perform_update(
    log,
    info: Optional[dict] = None,
    target_py_paths: Optional[list] = None,
    target_appimage_paths: Optional[list] = None,
    force_appimage: bool = False,
) -> dict:
    if info is None:
        info = check_for_updates(log=log)

    updated_files = []
    downloaded_ver = info.get("latest") or VERSION

    # Update emunas.pyz if available
    pyz_url = info.get("pyz_url")
    if pyz_url:
        try:
            pyz_bytes = _http_get_bytes(pyz_url, timeout=20.0)
            if pyz_bytes.startswith(b"#!") or pyz_bytes[:2] == b"PK":
                share_dir = HOME / ".local" / "share" / "nas-roms"
                pyz_dst = share_dir / "emunas.pyz"
                _atomic_write_bytes(pyz_dst, pyz_bytes, 0o755)
                updated_files.append(str(pyz_dst))
        except Exception:
            pass

    appimage_url = info.get("appimage_url") or ""
    if appimage_url and (force_appimage or (sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64", "amd64"))):
        if log:
            log("EmuNAS-x86_64.AppImage")
        bin_bytes = _http_get_bytes(appimage_url, timeout=60.0)
        if len(bin_bytes) < 1024 or bin_bytes[:4] != b"\x7fELF":
            raise RuntimeError("Downloaded AppImage binary is invalid (missing ELF header).")

        if target_appimage_paths is not None:
            app_targets = [Path(p) for p in target_appimage_paths]
        else:
            cands = []
            env_p = os.environ.get("EMUNAS_APPIMAGE_PATH", "").strip()
            if env_p:
                cands.append(Path(env_p))
            if APPIMAGE_PATH_FILE.is_file():
                fp = APPIMAGE_PATH_FILE.read_text(encoding="utf-8").strip()
                if fp:
                    cands.append(Path(fp))
            app_targets = [c for c in cands if c.is_file() and os.access(c.parent, os.W_OK)]

        for dst in app_targets:
            _atomic_write_bytes(dst, bin_bytes, 0o755)
            updated_files.append(str(dst))

    if updated_files:
        write_log(f"Updated EmuNAS to v{downloaded_ver}: {', '.join(updated_files)}")
    else:
        raise RuntimeError("No update files could be downloaded or applied.")

    return {"version": downloaded_ver, "files": updated_files}
