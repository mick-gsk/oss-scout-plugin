"""Offline unit tests for monorepo scanning, drift detection, capability matching, package managers, and .oss-scout.json policies."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from engine import deduplicate_and_rank, scan_workspace_deps  # noqa: E402
from models import Candidate  # noqa: E402
from workspace import (  # noqa: E402
    adapt_install_cmd,
    check_policy_violations,
    detect_package_managers,
    load_workspace_policy,
)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class TestWorkspaceMonorepo(unittest.TestCase):
    def test_recursive_monorepo_depth_3_plus_drift_and_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / "pnpm-workspace.yaml",
                "packages:\n  - 'apps/*'\n  - 'packages/**'\n  - '!packages/ignored/**'\n",
            )
            _write(root / "pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
            _write(
                root / "package.json",
                json.dumps(
                    {
                        "name": "monorepo-root",
                        "devDependencies": {"vitest": "^2.1.0"},
                    }
                ),
            )

            # Create 11 package.json files across depth 1..4 with zod drift
            pkg_paths = [
                ("apps/web/package.json", "^3.24.1", "dependencies"),
                ("apps/admin/package.json", "^3.24.1", "dependencies"),
                ("apps/mobile/subapp/package.json", "^3.24.1", "dependencies"),
                ("packages/core/schema/package.json", "^3.25.76", "dependencies"),
                ("packages/core/auth/package.json", "^3.25.76", "peerDependencies"),
                ("packages/services/billing/worker/package.json", "^3.25.76", "dependencies"),
                ("packages/services/pdf/package.json", "^3.24.1", "dependencies"),
                ("packages/ui/forms/package.json", "^3.24.1", "optionalDependencies"),
                ("packages/cli/tools/v2/package.json", "^3.25.76", "dependencies"),
                ("packages/sdk/client/package.json", "^3.25.76", "dependencies"),
                ("packages/sdk/server/package.json", "^3.24.1", "devDependencies"),
            ]
            for rel, ver, section in pkg_paths:
                _write(root / rel, json.dumps({section: {"zod": ver}}))

            # Heavy/ignored dirs that MUST be pruned
            _write(root / "node_modules/fake-pkg/package.json", json.dumps({"dependencies": {"zod": "0.0.1"}}))
            _write(root / "dist/package.json", json.dumps({"dependencies": {"zod": "0.0.2"}}))
            _write(root / ".turbo/cache/package.json", json.dumps({"dependencies": {"zod": "0.0.3"}}))
            _write(root / "packages/ignored/demo/package.json", json.dumps({"dependencies": {"zod": "0.0.4"}}))

            res = scan_workspace_deps(root, query="zod")
            self.assertEqual(res["manifests_scanned"], 12)  # root + 11 packages
            self.assertEqual(res["package_managers"], {"npm": "pnpm"})
            self.assertIn("packages/**", res["workspace_globs"])
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["drift_count"], 1)

            zod = res["dependencies"][0]
            self.assertEqual(zod["name"], "zod")
            self.assertEqual(zod["occurrence_count"], 11)
            self.assertTrue(zod["has_drift"])
            self.assertEqual(sorted(zod["versions"]), ["^3.24.1", "^3.25.76"])
            self.assertEqual(
                set(zod["sections"]),
                {"dependencies", "devDependencies", "peerDependencies", "optionalDependencies"},
            )
            sources = {occ["source"] for occ in zod["occurrences"]}
            self.assertIn("packages/services/billing/worker/package.json", sources)
            self.assertNotIn("packages/ignored/demo/package.json", sources)

    def test_capability_synonyms_and_local_node_modules_description(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / "package.json",
                json.dumps(
                    {
                        "dependencies": {
                            "valibot": "^1.0.0",
                            "luxon": "^3.5.0",
                            "ky": "^1.7.0",
                            "bullmq": "^5.10.0",
                            "jose": "^5.9.0",
                            "bottleneck": "^2.19.5",
                            "my-custom-spark": "^1.0.0",
                        }
                    }
                ),
            )
            _write(
                root / "node_modules/my-custom-spark/package.json",
                json.dumps(
                    {
                        "name": "my-custom-spark",
                        "description": "Zero-overhead SVG sparkline renderer for dashboards",
                        "keywords": ["telemetry", "sparkline"],
                    }
                ),
            )

            self.assertEqual([d["name"] for d in scan_workspace_deps(root, query="validation")["dependencies"]], ["valibot"])
            self.assertEqual([d["name"] for d in scan_workspace_deps(root, query="date")["dependencies"]], ["luxon"])
            self.assertEqual([d["name"] for d in scan_workspace_deps(root, query="http")["dependencies"]], ["ky"])
            self.assertEqual([d["name"] for d in scan_workspace_deps(root, query="queue")["dependencies"]], ["bullmq"])
            self.assertEqual([d["name"] for d in scan_workspace_deps(root, query="auth")["dependencies"]], ["jose"])
            self.assertEqual([d["name"] for d in scan_workspace_deps(root, query="rate-limit")["dependencies"]], ["bottleneck"])

            local_hit = scan_workspace_deps(root, query="sparkline")
            self.assertEqual(len(local_hit["dependencies"]), 1)
            self.assertEqual(local_hit["dependencies"][0]["name"], "my-custom-spark")
            self.assertEqual(local_hit["dependencies"][0]["match_reason"], "local_description:sparkline")

    def test_additional_manifest_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / "php-app/composer.json",
                json.dumps({"require": {"php": "^8.2", "guzzlehttp/guzzle": "^7.9"}, "require-dev": {"phpunit/phpunit": "^11.0"}}),
            )
            _write(
                root / "java-app/pom.xml",
                """<project xmlns="http://maven.apache.org/POM/4.0.0">
                  <dependencies>
                    <dependency>
                      <groupId>com.fasterxml.jackson.core</groupId>
                      <artifactId>jackson-databind</artifactId>
                      <version>2.18.0</version>
                    </dependency>
                    <dependency>
                      <groupId>org.junit.jupiter</groupId>
                      <artifactId>junit-jupiter</artifactId>
                      <version>5.11.0</version>
                      <scope>test</scope>
                    </dependency>
                  </dependencies>
                </project>""",
            )
            _write(
                root / "kotlin-app/build.gradle.kts",
                'dependencies {\n  implementation("io.ktor:ktor-client-core:3.0.0")\n  testImplementation("io.mockk:mockk:1.13.12")\n}\n',
            )
            _write(
                root / "dotnet-app/Service.csproj",
                """<Project Sdk="Microsoft.NET.Sdk">
                  <ItemGroup>
                    <PackageReference Include="FluentValidation" Version="11.10.0" />
                    <PackageReference Include="xunit" Version="2.9.0" PrivateAssets="all" />
                  </ItemGroup>
                </Project>""",
            )
            _write(
                root / "py-app/pyproject.toml",
                """[project]
name = "demo"
dependencies = ["pydantic>=2.9", "httpx>=0.27"]

[project.optional-dependencies]
dev = ["pytest>=8.0"]
""",
            )

            res = scan_workspace_deps(root)
            by_key = {(d["ecosystem"], d["name"]): d for d in res["dependencies"]}
            self.assertIn(("packagist", "guzzlehttp/guzzle"), by_key)
            self.assertEqual(by_key[("packagist", "phpunit/phpunit")]["sections"], ["devDependencies"])
            self.assertIn(("maven", "com.fasterxml.jackson.core:jackson-databind"), by_key)
            self.assertEqual(by_key[("maven", "org.junit.jupiter:junit-jupiter")]["sections"], ["devDependencies"])
            self.assertIn(("maven", "io.ktor:ktor-client-core"), by_key)
            self.assertEqual(by_key[("maven", "io.mockk:mockk")]["sections"], ["devDependencies"])
            self.assertIn(("nuget", "FluentValidation"), by_key)
            self.assertEqual(by_key[("nuget", "xunit")]["sections"], ["devDependencies"])
            self.assertIn(("pypi", "pydantic"), by_key)
            self.assertEqual(by_key[("pypi", "pytest")]["sections"], ["devDependencies"])

            # Capability search spans ecosystems (FluentValidation + pydantic)
            val_res = scan_workspace_deps(root, query="validation")
            val_names = {d["name"] for d in val_res["dependencies"]}
            self.assertEqual(val_names, {"FluentValidation", "pydantic"})

    def test_package_manager_detection_and_install_adaptation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
            _write(root / "uv.lock", "version = 1\n")
            pms = detect_package_managers(root)
            self.assertEqual(pms, {"npm": "pnpm", "pypi": "uv"})
            self.assertEqual(adapt_install_cmd("npm install zod", "npm", pms), "pnpm add zod")
            self.assertEqual(adapt_install_cmd("pip install pydantic", "pypi", pms), "uv add pydantic")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "yarn.lock", "# yarn\n")
            _write(root / "poetry.lock", "# poetry\n")
            pms = detect_package_managers(root)
            self.assertEqual(pms, {"npm": "yarn", "pypi": "poetry"})
            self.assertEqual(adapt_install_cmd("npm install @org/pkg", "npm", pms), "yarn add @org/pkg")
            self.assertEqual(adapt_install_cmd("pip install httpx", "pypi", pms), "poetry add httpx")

    def test_workspace_policy_filtering_and_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root / ".oss-scout.json",
                json.dumps(
                    {
                        "blocked_licenses": ["GPL", "AGPL"],
                        "preferred_ecosystems": ["npm", "github"],
                        "min_stars": 200,
                        "runtime_constraints": ["no-native-addons", "browser-safe"],
                        "blocked_packages": ["moment"],
                    }
                ),
            )
            policy = load_workspace_policy(root)
            self.assertEqual(policy["min_stars"], 200)
            self.assertEqual(policy["preferred_ecosystems"], ["npm", "github"])

            now = datetime(2026, 12, 22, tzinfo=timezone.utc)
            candidates = [
                Candidate(name="dayjs", ecosystem="npm", url="https://npmjs.com/package/dayjs", license="MIT", stars=47000, updated_at="2026-12-01T00:00:00Z"),
                Candidate(name="moment", ecosystem="npm", url="https://npmjs.com/package/moment", license="MIT", stars=48000, updated_at="2026-12-01T00:00:00Z"),
                Candidate(name="gpl-date", ecosystem="npm", url="https://npmjs.com/package/gpl-date", license="GPL-3.0", stars=5000, updated_at="2026-12-01T00:00:00Z"),
                Candidate(name="tiny-date", ecosystem="npm", url="https://npmjs.com/package/tiny-date", license="MIT", stars=50, updated_at="2026-12-01T00:00:00Z"),
                Candidate(name="native-date", ecosystem="npm", url="https://npmjs.com/package/native-date", description="Fast C++ addon using node-gyp", license="MIT", stars=2000, updated_at="2026-12-01T00:00:00Z"),
            ]
            ranked = deduplicate_and_rank(candidates, "date", policy=policy, now=now)
            self.assertEqual([c.name for c in ranked], ["dayjs"])

            # Direct dossier check catches npm.has_native_addon
            violations = check_policy_violations(
                {"name": "sharp", "ecosystem": "npm", "license": "Apache-2.0", "npm": {"has_native_addon": True}},
                policy,
            )
            self.assertIn("runtime_constraint:no-native-addons", violations)


if __name__ == "__main__":
    unittest.main()
