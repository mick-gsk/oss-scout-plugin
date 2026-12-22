"""Stdlib HTTP client with short TTL disk cache and optional GitHub token lookup."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "oss-scout-plugin/0.1 (+https://github.com/mick-gsk/oss-scout-plugin)"
DEFAULT_TTL_SECONDS = 600
_CACHED_GH_TOKEN: str | None = None
_GH_TOKEN_CHECKED = False


def _cache_dir() -> Path:
    base = os.environ.get("OSS_SCOUT_CACHE_DIR") or os.environ.get("PLUGIN_DATA")
    root = Path(base) / "cache" if base else Path(tempfile.gettempdir()) / "oss-scout-cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _cache_path(key: str) -> Path:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return _cache_dir() / f"{digest}.json"


def _read_cache(key: str, ttl: int) -> Any | None:
    if ttl <= 0 or os.environ.get("OSS_SCOUT_NO_CACHE") == "1":
        return None
    path = _cache_path(key)
    if not path.exists():
        return None
    try:
        age = time.time() - path.stat().st_mtime
        if age > ttl:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_cache(key: str, payload: Any) -> None:
    if os.environ.get("OSS_SCOUT_NO_CACHE") == "1":
        return
    path = _cache_path(key)
    try:
        path.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        return


def get_github_token() -> str | None:
    """Return GITHUB_TOKEN / GH_TOKEN from env, or via `gh auth token` if installed."""
    global _CACHED_GH_TOKEN, _GH_TOKEN_CHECKED
    if _GH_TOKEN_CHECKED:
        return _CACHED_GH_TOKEN
    _GH_TOKEN_CHECKED = True
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(var, "").strip()
        if val:
            _CACHED_GH_TOKEN = val
            return _CACHED_GH_TOKEN
    try:
        res = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            _CACHED_GH_TOKEN = res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        _CACHED_GH_TOKEN = None
    return _CACHED_GH_TOKEN


def fetch_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
    ttl: int = DEFAULT_TTL_SECONDS,
    github_auth: bool = False,
) -> tuple[Any | None, str | None]:
    """Fetch JSON over HTTPS with caching. Returns `(data, error_message)`."""
    cached = _read_cache(url, ttl)
    if cached is not None:
        return cached, None

    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    if github_auth:
        token = get_github_token()
        if token:
            req_headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            _write_cache(url, data)
            return data, None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, "not_found"
        return None, f"HTTP {exc.code}: {exc.reason}"
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return None, str(exc)


def fetch_gh_api(endpoint: str, *, ttl: int = DEFAULT_TTL_SECONDS) -> tuple[Any | None, str | None]:
    """Call GitHub REST API via `gh api` (works with proxy-exchanged tokens) or urllib fallback."""
    cache_key = f"gh_api:{endpoint}"
    cached = _read_cache(cache_key, ttl)
    if cached is not None:
        return cached, None

    try:
        res = subprocess.run(
            ["gh", "api", endpoint],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            _write_cache(cache_key, data)
            return data, None
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        data = None

    clean = endpoint.lstrip("/")
    return fetch_json(
        f"https://api.github.com/{clean}",
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        ttl=ttl,
        github_auth=True,
    )
