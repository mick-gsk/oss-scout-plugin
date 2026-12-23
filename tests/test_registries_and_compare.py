"""Offline fixture tests for registries (OSV, OpenSSF, npm fit, Maven/NuGet/RubyGems/Go) and oss_compare."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import engine  # noqa: E402
import registries  # noqa: E402


class TestRegistriesAndCompare(unittest.TestCase):
    def test_osv_vulnerabilities_clean_and_vulnerable_and_fallback(self) -> None:
        with mock.patch("registries.fetch_json", return_value=({}, None)):
            clean = registries.fetch_osv_vulnerabilities("npm", "zod", "3.24.0")
            self.assertTrue(clean["checked"])
            self.assertEqual(clean["count"], 0)
            self.assertEqual(clean["max_severity"], "NONE")

        vuln_fixture = {
            "vulns": [
                {
                    "id": "GHSA-xxxx-yyyy-zzzz",
                    "aliases": ["CVE-2025-12345"],
                    "database_specific": {"severity": "HIGH"},
                }
            ]
        }
        with mock.patch("registries.fetch_json", return_value=(vuln_fixture, None)):
            bad = registries.fetch_osv_vulnerabilities("pypi", "example-pkg", "1.0.0")
            self.assertTrue(bad["checked"])
            self.assertEqual(bad["count"], 1)
            self.assertEqual(bad["max_severity"], "HIGH")
            self.assertEqual(bad["ids"], ["CVE-2025-12345"])

        with mock.patch("registries.fetch_json", return_value=(None, "timeout")):
            degraded = registries.fetch_osv_vulnerabilities("npm", "zod", "3.24.0")
            self.assertFalse(degraded["checked"])
            self.assertEqual(degraded["error"], "timeout")

    def test_openssf_scorecard_available_and_404_fallback(self) -> None:
        sc_fixture = {
            "date": "2026-12-15",
            "score": 7.4,
            "checks": [
                {"name": "Maintained", "score": 10},
                {"name": "Vulnerabilities", "score": 10},
                {"name": "Irrelevant-Check", "score": 3},
            ],
        }
        with mock.patch("registries.fetch_json", return_value=(sc_fixture, None)):
            sc = registries.fetch_openssf_scorecard("colinhacks/zod")
            self.assertTrue(sc["available"])
            self.assertEqual(sc["score"], 7.4)
            self.assertEqual(sc["checks"], {"Maintained": 10, "Vulnerabilities": 10})

        with mock.patch("registries.fetch_json", return_value=(None, "not_found")):
            missing = registries.fetch_openssf_scorecard("small/repo")
            self.assertFalse(missing["available"])
            self.assertIsNone(missing["score"])
            self.assertNotIn("error", missing)

    def test_npm_package_details_types_format_size_and_native(self) -> None:
        # Bundled types + dual ESM/CJS
        zod_latest = {
            "name": "zod",
            "version": "3.25.0",
            "types": "./index.d.ts",
            "main": "./lib/index.js",
            "module": "./lib/index.mjs",
            "dependencies": {},
            "dist": {"unpackedSize": 642_000},
        }
        with mock.patch("registries.fetch_json", return_value=(zod_latest, None)):
            meta = registries.fetch_npm_package_details("zod")
            assert meta is not None
            self.assertEqual(meta["typescript_types"], "bundled")
            self.assertEqual(meta["module_format"], "dual")
            self.assertEqual(meta["direct_dependencies"], 0)
            self.assertEqual(meta["unpacked_size"], "642 KB")
            self.assertFalse(meta["has_native_addon"])

        # No bundled types -> falls back to @types/<pkg>, plus native addon detection
        native_latest = {
            "name": "better-sqlite3",
            "version": "11.0.0",
            "main": "lib/index.js",
            "gypfile": True,
            "dependencies": {"bindings": "^1.5.0", "prebuild-install": "^7.1.1"},
            "scripts": {"install": "prebuild-install || node-gyp rebuild"},
            "dist": {"unpackedSize": 1_850_000},
        }
        def fake_fetch(url: str, **kwargs: object) -> tuple[dict | None, str | None]:
            if url.endswith("/better-sqlite3/latest"):
                return native_latest, None
            if "%40types%2Fbetter-sqlite3" in url:
                return {"name": "@types/better-sqlite3"}, None
            return None, "not_found"

        with mock.patch("registries.fetch_json", side_effect=fake_fetch):
            meta2 = registries.fetch_npm_package_details("better-sqlite3")
            assert meta2 is not None
            self.assertEqual(meta2["typescript_types"], "@types/better-sqlite3")
            self.assertEqual(meta2["module_format"], "cjs")
            self.assertEqual(meta2["direct_dependencies"], 2)
            self.assertEqual(meta2["unpacked_size"], "1.9 MB")
            self.assertTrue(meta2["has_native_addon"])
            self.assertTrue(meta2["has_install_scripts"])

    def test_new_ecosystem_adapters_with_fixtures(self) -> None:
        maven_fixture = {
            "response": {
                "docs": [
                    {"g": "com.fasterxml.jackson.core", "a": "jackson-databind", "latestVersion": "2.18.2", "timestamp": 1735000000000, "versionCount": 140}
                ]
            }
        }
        with mock.patch("registries.fetch_json", return_value=(maven_fixture, None)):
            items, err = registries.search_maven("jackson")
            self.assertIsNone(err)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].name, "com.fasterxml.jackson.core:jackson-databind")
            self.assertEqual(items[0].ecosystem, "maven")

        nuget_fixture = {
            "data": [
                {
                    "id": "FluentValidation",
                    "version": "11.11.0",
                    "description": "Popular .NET validation library",
                    "totalDownloads": 480_000_000,
                    "projectUrl": "https://github.com/FluentValidation/FluentValidation",
                    "tags": ["validation", "dotnet"],
                }
            ]
        }
        with mock.patch("registries.fetch_json", return_value=(nuget_fixture, None)):
            items, err = registries.search_nuget("validation")
            self.assertIsNone(err)
            self.assertEqual(items[0].name, "FluentValidation")
            self.assertEqual(items[0].install_cmd, "dotnet add package FluentValidation")

        rubygems_fixture = [
            {
                "name": "sidekiq",
                "version": "7.3.0",
                "info": "Simple, efficient background processing for Ruby",
                "downloads": 240_000_000,
                "licenses": ["LGPL-3.0"],
                "source_code_uri": "https://github.com/sidekiq/sidekiq",
                "project_uri": "https://rubygems.org/gems/sidekiq",
            }
        ]
        with mock.patch("registries.fetch_json", return_value=(rubygems_fixture, None)):
            items, err = registries.search_rubygems("sidekiq")
            self.assertIsNone(err)
            self.assertEqual(items[0].name, "sidekiq")
            self.assertEqual(items[0].license, "LGPL-3.0")

        gh_go_fixture = {
            "items": [
                {
                    "full_name": "spf13/cobra",
                    "html_url": "https://github.com/spf13/cobra",
                    "description": "A Commander for modern Go CLI interactions",
                    "language": "Go",
                    "license": {"spdx_id": "Apache-2.0"},
                    "stargazers_count": 38000,
                    "pushed_at": "2026-12-01T00:00:00Z",
                    "archived": False,
                    "topics": ["cli", "go"],
                }
            ]
        }
        with mock.patch("registries.fetch_gh_api", return_value=(gh_go_fixture, None)):
            items, err = registries.search_go("cobra")
            self.assertIsNone(err)
            self.assertEqual(items[0].name, "spf13/cobra")
            self.assertEqual(items[0].install_cmd, "go get github.com/spf13/cobra")

    def test_oss_compare_matrix_with_policy_and_partial_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
            (root / ".oss-scout.json").write_text(
                json.dumps({"blocked_licenses": ["GPL"], "runtime_constraints": ["no-native-addons"]}),
                encoding="utf-8",
            )

            dossiers = {
                "npm:zod": {
                    "ok": True,
                    "target": "npm:zod",
                    "dossier": {
                        "name": "zod",
                        "ecosystem": "npm",
                        "url": "https://www.npmjs.com/package/zod",
                        "install_cmd": "pnpm add zod",
                        "version": "3.25.0",
                        "stars": 38000,
                        "monthly_downloads": 80_000_000,
                        "age": "12d",
                        "license": "MIT",
                        "license_tier": "permissive",
                        "archived": False,
                        "deprecated": False,
                        "security": {
                            "osv": {"checked": True, "count": 0, "max_severity": "NONE", "ids": []},
                            "openssf_scorecard": {"available": True, "score": 6.8},
                        },
                        "npm": {
                            "typescript_types": "bundled",
                            "module_format": "dual",
                            "direct_dependencies": 0,
                            "unpacked_size": "642 KB",
                            "has_native_addon": False,
                        },
                        "policy_violations": [],
                    },
                },
                "npm:bad-pkg": {
                    "ok": True,
                    "target": "npm:bad-pkg",
                    "dossier": {
                        "name": "bad-pkg",
                        "ecosystem": "npm",
                        "url": "https://www.npmjs.com/package/bad-pkg",
                        "install_cmd": "pnpm add bad-pkg",
                        "version": "1.0.0",
                        "stars": 200,
                        "monthly_downloads": 1000,
                        "age": "2.0y",
                        "license": "GPL-3.0",
                        "license_tier": "copyleft",
                        "archived": False,
                        "deprecated": False,
                        "security": {
                            "osv": {"checked": True, "count": 2, "max_severity": "HIGH", "ids": ["CVE-2025-0001"]},
                            "openssf_scorecard": {"available": False, "score": None},
                        },
                        "npm": {
                            "typescript_types": "none",
                            "module_format": "cjs",
                            "direct_dependencies": 14,
                            "unpacked_size": "4.2 MB",
                            "has_native_addon": True,
                        },
                        "policy_violations": ["blocked_license:GPL-3.0", "runtime_constraint:no-native-addons"],
                    },
                },
                "npm:missing-pkg": {"ok": False, "target": "npm:missing-pkg", "error": "package_not_found"},
            }

            def fake_inspect(target: str, *, workspace: object = None) -> dict:
                return dossiers[target]

            with mock.patch.object(engine, "inspect_target", side_effect=fake_inspect):
                comp = engine.compare_targets(["npm:zod", "npm:bad-pkg", "npm:missing-pkg"], workspace=root)

            self.assertTrue(comp["ok"])
            self.assertEqual(comp["count"], 3)
            self.assertTrue(comp["policy_active"])
            self.assertEqual(comp["items"][0]["verdict"], "Strong candidate")
            self.assertTrue(comp["items"][1]["verdict"].startswith("Avoid"))
            self.assertIn("Error", comp["items"][2]["verdict"])

            md = engine.format_compare_markdown(comp)
            self.assertIn("### OSS Compare (3 candidates)", md)
            self.assertIn("6.8/10", md)
            self.assertIn("bundled / dual", md)
            self.assertIn("⚠️ 2 (HIGH)", md)
            self.assertIn("`pnpm add zod`", md)
            self.assertIn("`.oss-scout.json`", md)


if __name__ == "__main__":
    unittest.main()
