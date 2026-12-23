"""Offline unit tests for http_client.py: caching, WSL gh.exe fallback, token refresh, and rate-limit parsing."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import http_client  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class TestHttpClient(unittest.TestCase):
    def setUp(self) -> None:
        http_client.reset_github_token_cache()

    def tearDown(self) -> None:
        http_client.reset_github_token_cache()

    def test_wsl_gh_exe_fallback_and_non_sticky_none_token(self) -> None:
        env_clean = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
        with mock.patch.dict(os.environ, env_clean, clear=True):
            # First lookup: no gh/gh.exe -> returns None
            with mock.patch("http_client.shutil.which", return_value=None):
                self.assertIsNone(http_client.get_github_token(now=100.0))

            # Env token set later MUST be picked up immediately (not blocked by cached None)
            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_late_env_token"}):
                self.assertEqual(http_client.get_github_token(now=101.0), "ghp_late_env_token")

            # After negative TTL expires (100 + 35 > 30s), gh.exe fallback is discovered
            def fake_which(name: str) -> str | None:
                return "/mnt/c/Program Files/GitHub CLI/gh.exe" if name == "gh.exe" else None

            fake_proc = subprocess.CompletedProcess(["gh.exe", "auth", "token"], 0, stdout="gho_wsl_token\n", stderr="")
            with mock.patch("http_client.shutil.which", side_effect=fake_which):
                with mock.patch("http_client.subprocess.run", return_value=fake_proc) as run_mock:
                    token = http_client.get_github_token(now=140.0)
                    self.assertEqual(token, "gho_wsl_token")
                    run_mock.assert_called_once()
                    self.assertEqual(run_mock.call_args[0][0][0], "/mnt/c/Program Files/GitHub CLI/gh.exe")

    def test_rate_limit_header_formatting(self) -> None:
        msg = http_client.format_rate_limit_error(
            403,
            "rate limit exceeded",
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1766484000"},
            is_github=True,
            now_ts=1766483400.0,
        )
        self.assertIn("GitHub rate limit exceeded", msg)
        self.assertIn("remaining=0", msg)
        self.assertIn("resets in ~10m", msg)
        self.assertIn("GITHUB_TOKEN", msg)

        msg429 = http_client.format_rate_limit_error(
            429,
            "Too Many Requests",
            {"Retry-After": "45"},
            is_github=False,
        )
        self.assertIn("Rate limit exceeded (HTTP 429)", msg429)
        self.assertIn("retry_after=45s", msg429)

    def test_fetch_json_disk_cache_and_post_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"OSS_SCOUT_CACHE_DIR": tmp, "OSS_SCOUT_NO_CACHE": "0"}):
                calls: list[tuple[str, str, bytes | None]] = []

                def fake_urlopen(req: object, timeout: float = 8.0) -> _FakeResponse:
                    calls.append((req.full_url, req.get_method(), req.data))  # type: ignore[attr-defined]
                    return _FakeResponse({"call": len(calls)})

                with mock.patch("http_client.urllib.request.urlopen", side_effect=fake_urlopen):
                    d1, e1 = http_client.fetch_json("https://api.osv.dev/v1/query", json_body={"package": {"name": "zod"}})
                    d2, e2 = http_client.fetch_json("https://api.osv.dev/v1/query", json_body={"package": {"name": "zod"}})
                    d3, e3 = http_client.fetch_json("https://api.osv.dev/v1/query", json_body={"package": {"name": "yup"}})

                self.assertIsNone(e1)
                self.assertIsNone(e2)
                self.assertIsNone(e3)
                self.assertEqual(d1, {"call": 1})
                self.assertEqual(d2, {"call": 1})  # served from disk cache
                self.assertEqual(d3, {"call": 2})  # different POST body -> separate cache entry
                self.assertEqual(calls[0][1], "POST")

    def test_fetch_json_http_403_rate_limit_error_propagated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"OSS_SCOUT_CACHE_DIR": tmp, "OSS_SCOUT_NO_CACHE": "1"}):
                err = urllib.error.HTTPError(
                    url="https://api.github.com/repos/foo/bar",
                    code=403,
                    msg="Forbidden",
                    hdrs={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1766484000"},  # type: ignore[arg-type]
                    fp=io.BytesIO(b"{}"),
                )
                with mock.patch("http_client.urllib.request.urlopen", side_effect=err):
                    data, err_msg = http_client.fetch_json("https://api.github.com/repos/foo/bar", github_auth=False)
                self.assertIsNone(data)
                assert err_msg is not None
                self.assertIn("GitHub rate limit exceeded", err_msg)
                self.assertIn("remaining=0", err_msg)


if __name__ == "__main__":
    unittest.main()
