"""Offline unit tests for oss_compose: goal decomposition, hybrid local+external composition, overlap, and boundary checks."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import composer  # noqa: E402
import mcp_server  # noqa: E402


class TestComposer(unittest.TestCase):
    def test_decompose_goal_english_and_german(self) -> None:
        steps_en = composer.decompose_goal("I want to scrape web tables -> validate schema -> write to postgres mcp")
        self.assertEqual(len(steps_en), 3)
        self.assertEqual(steps_en[0]["capability"], "scrape web tables")
        self.assertEqual(steps_en[1]["capability"], "validate schema")
        self.assertEqual(steps_en[2]["kind"], "plugin")

        steps_de = composer.decompose_goal("Ich möchte PDF Tabellen extrahieren und in Postgres speichern")
        self.assertEqual(len(steps_de), 2)
        self.assertEqual(steps_de[0]["capability"], "PDF Tabellen extrahieren")
        self.assertEqual(steps_de[1]["capability"], "in Postgres speichern")

    def test_compose_hybrid_local_reuse_and_external_plugins_plus_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({"dependencies": {"zod": "^3.25.0"}}),
                encoding="utf-8",
            )

            fixture_results = {
                "playwright mcp": {
                    "results": [
                        {
                            "name": "microsoft/playwright-mcp",
                            "ecosystem": "mcp",
                            "kind": "mcp",
                            "url": "https://github.com/microsoft/playwright-mcp",
                            "repo_url": "https://github.com/microsoft/playwright-mcp",
                            "stars": 14000,
                            "monthly_downloads": 0,
                            "metrics_available": True,
                            "license": "Apache-2.0",
                            "license_tier": "permissive",
                            "age": "4d",
                            "install_cmd": "npx -y @playwright/mcp",
                        },
                        {
                            "name": "org/all-in-one-etl-mcp",
                            "ecosystem": "mcp",
                            "kind": "mcp",
                            "url": "https://github.com/org/all-in-one-etl-mcp",
                            "repo_url": "https://github.com/org/all-in-one-etl-mcp",
                            "stars": 800,
                            "monthly_downloads": 0,
                            "metrics_available": True,
                            "license": "MIT",
                            "license_tier": "permissive",
                            "age": "12d",
                            "install_cmd": "npx -y @org/all-in-one-etl-mcp",
                        },
                    ],
                    "errors": {},
                },
                "validation": {
                    "results": [
                        {
                            "name": "valibot",
                            "ecosystem": "npm",
                            "kind": "library",
                            "url": "https://www.npmjs.com/package/valibot",
                            "repo_url": "https://github.com/fabian-hiller/valibot",
                            "stars": 9000,
                            "monthly_downloads": 5_000_000,
                            "metrics_available": True,
                            "license": "MIT",
                            "license_tier": "permissive",
                            "age": "10d",
                            "install_cmd": "pnpm add valibot",
                        }
                    ],
                    "errors": {},
                },
                "postgres mcp": {
                    "results": [
                        {
                            "name": "modelcontextprotocol/server-postgres",
                            "ecosystem": "mcp",
                            "kind": "mcp",
                            "url": "https://github.com/modelcontextprotocol/servers",
                            "repo_url": "https://github.com/modelcontextprotocol/servers",
                            "stars": 25000,
                            "monthly_downloads": 0,
                            "metrics_available": True,
                            "license": "MIT",
                            "license_tier": "permissive",
                            "age": "2d",
                            "install_cmd": "npx -y @modelcontextprotocol/server-postgres",
                        },
                        {
                            "name": "org/all-in-one-etl-mcp",
                            "ecosystem": "mcp",
                            "kind": "mcp",
                            "url": "https://github.com/org/all-in-one-etl-mcp",
                            "repo_url": "https://github.com/org/all-in-one-etl-mcp",
                            "stars": 800,
                            "monthly_downloads": 0,
                            "metrics_available": True,
                            "license": "MIT",
                            "license_tier": "permissive",
                            "age": "12d",
                            "install_cmd": "npx -y @org/all-in-one-etl-mcp",
                        },
                    ],
                    "errors": {},
                },
            }

            def fake_search(query: str, **kwargs: object) -> dict:
                return fixture_results[query]

            plan = composer.compose_solution(
                "Capture web tables, validate schema, and save into Postgres",
                steps=[
                    {"capability": "Browser DOM capture", "query": "playwright mcp", "kind": "plugin"},
                    {"capability": "Schema validation", "query": "validation", "kind": "library"},
                    {"capability": "Postgres writes", "query": "postgres mcp", "kind": "plugin"},
                ],
                search_fn=fake_search,
                workspace=root,
            )

            self.assertTrue(plan["ok"])
            self.assertEqual(plan["step_count"], 3)
            self.assertEqual(plan["steps"][0]["mode"], "MCP / Plugin")
            self.assertEqual(plan["steps"][0]["selected"]["name"], "microsoft/playwright-mcp")
            self.assertEqual(plan["steps"][1]["mode"], "Reuse local")
            self.assertEqual(plan["steps"][1]["selected"]["name"], "zod")
            self.assertEqual(plan["steps"][2]["mode"], "MCP / Plugin")
            self.assertEqual(plan["steps"][2]["selected"]["name"], "modelcontextprotocol/server-postgres")

            # Overlap candidate spanning 2 steps is surfaced
            self.assertEqual(len(plan["unified_candidates"]), 1)
            self.assertEqual(plan["unified_candidates"][0]["name"], "org/all-in-one-etl-mcp")
            self.assertEqual(plan["unified_candidates"][0]["covers"], ["Browser DOM capture", "Postgres writes"])

            # Only external pieces are in install_commands (not locally installed zod)
            self.assertEqual(
                plan["install_commands"],
                ["npx -y @playwright/mcp", "npx -y @modelcontextprotocol/server-postgres"],
            )

            md = composer.format_compose_markdown(plan)
            self.assertIn("### OSS Compose:", md)
            self.assertIn("Reuse local", md)
            self.assertIn("**zod**", md)
            self.assertIn("Multi-part overlap", md)
            self.assertIn("Hybrid reuse: 1 part(s) already covered", md)

    def test_compose_flags_copyleft_and_cross_runtime_boundaries(self) -> None:
        fixture = {
            "pdf extraction": {
                "results": [
                    {
                        "name": "pymupdf",
                        "ecosystem": "pypi",
                        "kind": "library",
                        "url": "https://pypi.org/project/pymupdf",
                        "license": "AGPL-3.0",
                        "license_tier": "copyleft",
                        "stars": 5000,
                        "monthly_downloads": 1_000_000,
                        "age": "15d",
                        "install_cmd": "pip install pymupdf",
                    }
                ],
                "errors": {},
            },
            "job queue": {
                "results": [
                    {
                        "name": "bullmq",
                        "ecosystem": "npm",
                        "kind": "library",
                        "url": "https://npmjs.com/package/bullmq",
                        "license": "MIT",
                        "license_tier": "permissive",
                        "stars": 6500,
                        "monthly_downloads": 3_000_000,
                        "age": "5d",
                        "install_cmd": "npm install bullmq",
                    }
                ],
                "errors": {},
            },
        }

        plan = composer.compose_solution(
            "Extract PDF tables and process in background queue",
            steps=["pdf extraction", "job queue"],
            search_fn=lambda q, **kw: fixture[q],
        )
        notes_text = "\n".join(plan["integration_notes"])
        self.assertIn("License boundary", notes_text)
        self.assertIn("Cross-runtime boundary", notes_text)

    def test_mcp_server_handles_oss_compose_tool(self) -> None:
        fake_plan = {
            "ok": True,
            "goal": "scrape and store",
            "step_count": 2,
            "steps": [
                {"capability": "scrape", "mode": "MCP / Plugin", "role_note": "Use playwright-mcp for scrape", "selected": {"name": "playwright-mcp", "license": "Apache-2.0", "license_tier": "permissive"}, "alternatives": []},
                {"capability": "store", "mode": "MCP / Plugin", "role_note": "Use postgres-mcp for store", "selected": {"name": "postgres-mcp", "license": "MIT", "license_tier": "permissive"}, "alternatives": []},
            ],
            "unified_candidates": [],
            "integration_notes": ["Suggested wiring flow: scrape [playwright-mcp] -> store [postgres-mcp]."],
            "install_commands": ["npx -y @playwright/mcp"],
            "errors": {},
        }
        with mock.patch.object(mcp_server, "compose_solution", return_value=fake_plan):
            resp = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {"name": "oss_compose", "arguments": {"goal": "scrape and store"}},
                }
            )
        assert resp is not None
        self.assertFalse(resp["result"]["isError"])
        self.assertIn("### OSS Compose: `scrape and store`", resp["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
