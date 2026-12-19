"""Lightweight GitHub API client with persistent ETag/TTL caching and rate-limit handling."""
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from .. import APP_TITLE, VERSION
from ..system import CONF_DIR

GITHUB_CACHE_FILE = CONF_DIR / "github_cache.json"


def _load_cache(cache_file: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    target = cache_file or GITHUB_CACHE_FILE
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _save_cache(cache: dict[str, dict[str, Any]], cache_file: Optional[Path] = None) -> None:
    target = cache_file or GITHUB_CACHE_FILE
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".emunas_ghcache_", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cache, f, indent=2, ensure_ascii=False)
            os.replace(tmp, target)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        pass


def _format_rate_limit_error(err: urllib.error.HTTPError) -> str:
    reset_hdr = err.headers.get("X-RateLimit-Reset") if err.headers else None
    wait_msg = ""
    if reset_hdr:
        try:
            secs = max(0, int(reset_hdr) - int(time.time()))
            mins = max(1, (secs + 59) // 60)
            wait_msg = f" Retry in ~{mins} min."
        except (TypeError, ValueError):
            pass
    return f"GitHub API rate limit reached (HTTP {err.code}).{wait_msg} Set GITHUB_TOKEN to raise the limit."


def _is_rate_limit(err: urllib.error.HTTPError) -> bool:
    if err.code == 429:
        return True
    if err.code == 403 and err.headers:
        rem = err.headers.get("X-RateLimit-Remaining")
        if rem is not None and rem.strip() == "0":
            return True
    return False


def fetch_github_json(
    url: str,
    ttl_sec: float = 600.0,
    timeout: float = 8.0,
    cache_file: Optional[Path] = None,
    use_cache: bool = True,
) -> Any:
    """
    Fetches JSON from GitHub API using persistent TTL + ETag (If-None-Match).
    A 304 Not Modified response refreshes the TTL without consuming GitHub rate-limit quota.
    """
    cache = _load_cache(cache_file) if use_cache else {}
    entry = cache.get(url) if isinstance(cache.get(url), dict) else None
    now = time.time()

    if use_cache and entry and "payload" in entry and ttl_sec > 0:
        last_ts = float(entry.get("ts") or 0.0)
        if (now - last_ts) < ttl_sec:
            return entry["payload"]

    headers = {
        "User-Agent": f"{APP_TITLE}/{VERSION}",
        "Accept": "application/vnd.github+json",
    }
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if use_cache and entry and entry.get("etag"):
        headers["If-None-Match"] = str(entry["etag"])

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            etag = resp.headers.get("ETag", "") if resp.headers else ""
            if use_cache:
                cache[url] = {"etag": etag, "ts": now, "payload": payload}
                _save_cache(cache, cache_file)
            return payload
    except urllib.error.HTTPError as e:
        if e.code == 304 and entry and "payload" in entry:
            entry["ts"] = now
            cache[url] = entry
            _save_cache(cache, cache_file)
            return entry["payload"]
        if _is_rate_limit(e):
            if entry and "payload" in entry:
                # Gracefully serve stale cached payload instead of hard-failing
                return entry["payload"]
            raise RuntimeError(_format_rate_limit_error(e)) from e
        raise
