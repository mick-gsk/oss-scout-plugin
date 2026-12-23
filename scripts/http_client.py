"""Stdlib HTTP client with short TTL disk cache, rate-limit diagnostics, and optional GitHub token lookup."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

USER_AGENT = "oss-scout-plugin/0.2 (+https://github.com/mick-gsk/oss-scout-plugin)"
DEFAULT_TTL_SECONDS = 600
_GH_TOKEN_POSITIVE_TTL = 600.0
_GH_TOKEN_NEGATIVE_TTL = 30.0

_CACHED_CLI_TOKEN: str | None = None
_CLI_TOKEN_CHECKED_AT: float = 0.0
_CLI_TOKEN_HAS_VALUE: bool = False


def reset_github_token_cache() -> None:
    """Clear the cached CLI GitHub token state (primarily for tests or re-auth)."""
    global _CACHED_CLI_TOKEN, _CLI_TOKEN_CHECKED_AT, _CLI_TOKEN_HAS_VALUE
    _CACHED_CLI_TOKEN = None
    _CLI_TOKEN_CHECKED_AT = 0.0
    _CLI_TOKEN_HAS_VALUE = False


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


def resolve_gh_binary() -> str | None:
    """Locate `gh`, falling back to `gh.exe` for WSL environments without a Linux `gh` install."""
    for candidate in ("gh", "gh.exe"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def get_github_token(*, now: float | None = None) -> str | None:
    """Return GITHUB_TOKEN / GH_TOKEN from env, or via `gh`/`gh.exe auth token` with bounded caching."""
    global _CACHED_CLI_TOKEN, _CLI_TOKEN_CHECKED_AT, _CLI_TOKEN_HAS_VALUE

    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(var, "").strip()
        if val:
            return val

    current = time.monotonic() if now is None else now
    if _CLI_TOKEN_CHECKED_AT > 0.0:
        ttl = _GH_TOKEN_POSITIVE_TTL if _CLI_TOKEN_HAS_VALUE else _GH_TOKEN_NEGATIVE_TTL
        if (current - _CLI_TOKEN_CHECKED_AT) < ttl:
            return _CACHED_CLI_TOKEN

    _CLI_TOKEN_CHECKED_AT = current
    _CACHED_CLI_TOKEN = None
    _CLI_TOKEN_HAS_VALUE = False

    gh_bin = resolve_gh_binary()
    if not gh_bin:
        return None

    try:
        res = subprocess.run(
            [gh_bin, "auth", "token"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        token = res.stdout.strip()
        if res.returncode == 0 and token:
            _CACHED_CLI_TOKEN = token
            _CLI_TOKEN_HAS_VALUE = True
    except (OSError, subprocess.SubprocessError):
        _CACHED_CLI_TOKEN = None
        _CLI_TOKEN_HAS_VALUE = False
    return _CACHED_CLI_TOKEN


def _header_get(headers: Mapping[str, str] | None, name: str) -> str | None:
    if not headers:
        return None
    target = name.lower()
    for key, val in headers.items():
        if str(key).lower() == target and val is not None:
            return str(val).strip()
    return None


def format_rate_limit_error(
    code: int,
    reason: str,
    headers: Mapping[str, str] | None,
    *,
    is_github: bool = False,
    now_ts: float | None = None,
) -> str:
    """Format an HTTP error message, enriching 403/429 responses with rate-limit reset details."""
    remaining = _header_get(headers, "X-RateLimit-Remaining")
    reset_raw = _header_get(headers, "X-RateLimit-Reset")
    retry_after = _header_get(headers, "Retry-After")

    is_rate_limited = code == 429 or (code == 403 and (remaining == "0" or bool(retry_after) or bool(reset_raw)))
    if not is_rate_limited:
        return f"HTTP {code}: {reason}"

    details: list[str] = []
    if remaining is not None:
        details.append(f"remaining={remaining}")
    if retry_after:
        details.append(f"retry_after={retry_after}s" if retry_after.isdigit() else f"retry_after={retry_after}")
    if reset_raw and reset_raw.isdigit():
        reset_epoch = int(reset_raw)
        ref = time.time() if now_ts is None else now_ts
        wait_secs = max(0, int(reset_epoch - ref))
        reset_iso = datetime.fromtimestamp(reset_epoch, tz=timezone.utc).strftime("%H:%M:%SZ")
        if wait_secs >= 60:
            details.append(f"resets in ~{(wait_secs + 59) // 60}m ({reset_iso})")
        else:
            details.append(f"resets in {wait_secs}s ({reset_iso})")

    prefix = "GitHub rate limit exceeded" if is_github else "Rate limit exceeded"
    suffix = f" ({', '.join(details)})" if details else ""
    tip = "; set GITHUB_TOKEN or run 'gh auth login' for higher limits" if is_github else ""
    return f"{prefix} (HTTP {code}){suffix}{tip}"


def _build_cache_key(url: str, method: str, body_bytes: bytes | None) -> str:
    if method.upper() == "GET" and body_bytes is None:
        return url
    body_hash = hashlib.sha256(body_bytes or b"").hexdigest()[:16]
    return f"{method.upper()}:{url}:{body_hash}"


def fetch_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
    ttl: int = DEFAULT_TTL_SECONDS,
    github_auth: bool = False,
    method: str = "GET",
    json_body: Any | None = None,
) -> tuple[Any | None, str | None]:
    """Fetch JSON over HTTPS with caching (supports GET and POST). Returns `(data, error_message)`."""
    body_bytes: bytes | None = None
    if json_body is not None:
        body_bytes = json.dumps(json_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if method.upper() == "GET":
            method = "POST"

    cache_key = _build_cache_key(url, method, body_bytes)
    cached = _read_cache(cache_key, ttl)
    if cached is not None:
        return cached, None

    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if body_bytes is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    if github_auth:
        token = get_github_token()
        if token:
            req_headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method.upper())
    is_github = github_auth or "api.github.com" in url
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            _write_cache(cache_key, data)
            return data, None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, "not_found"
        err_msg = format_rate_limit_error(exc.code, str(exc.reason), exc.headers, is_github=is_github)
        return None, err_msg
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return None, str(exc)


def fetch_gh_api(endpoint: str, *, ttl: int = DEFAULT_TTL_SECONDS) -> tuple[Any | None, str | None]:
    """Call GitHub REST API via `gh`/`gh.exe api` (works with proxy-exchanged tokens) or urllib fallback."""
    cache_key = f"gh_api:{endpoint}"
    cached = _read_cache(cache_key, ttl)
    if cached is not None:
        return cached, None

    gh_bin = resolve_gh_binary()
    gh_err: str | None = None
    if gh_bin:
        try:
            res = subprocess.run(
                [gh_bin, "api", endpoint],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                _write_cache(cache_key, data)
                return data, None
            stderr = (res.stderr or "").strip()
            if stderr and any(tok in stderr.lower() for tok in ("rate limit", "403", "429")):
                gh_err = f"gh api: {stderr.splitlines()[0][:180]}"
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass

    clean = endpoint.lstrip("/")
    data, err = fetch_json(
        f"https://api.github.com/{clean}",
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        ttl=ttl,
        github_auth=True,
    )
    if err and gh_err and "rate limit" not in err.lower():
        return None, f"{err} ({gh_err})"
    return data, err
