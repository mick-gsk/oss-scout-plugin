"""End-to-end tests for plugin metadata and stdio MCP server protocol."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import mcp_server  # noqa: E402


class TestPluginAndMcpServer(unittest.TestCase):
    def test_plugin_manifest_and_structure(self) -> None:
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "oss-scout")
        self.assertEqual(manifest["version"], "0.2.0")
        prompts = manifest.get("suggestedPrompts")
        self.assertIsInstance(prompts, list)
        self.assertEqual(len(prompts), 3)
        for p in prompts:
            self.assertIsInstance(p, str)
            self.assertTrue(p.strip())
        self.assertTrue((ROOT / "rules" / "AGENTS.md").is_file())
        skill_text = (ROOT / "skills" / "oss-scout" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_text.startswith("---\nname: oss-scout\n"))
        self.assertTrue((ROOT / "skills" / "oss-scout" / "references" / "decision-matrix.md").is_file())

    def test_mcp_config_launches_from_different_cwd(self) -> None:
        cfg = json.loads((ROOT / "mcp_config.json").read_text(encoding="utf-8"))
        server_cfg = cfg["mcpServers"]["oss-scout"]
        env = dict(os.environ)
        env["PLUGIN_ROOT"] = str(ROOT)

        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "oss_check_deps", "arguments": {"workspace": str(ROOT)}},
            },
            {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"

        with tempfile.TemporaryDirectory() as other_cwd:
            proc = subprocess.run(
                [server_cfg["command"], *server_cfg["args"]],
                input=stdin_payload,
                capture_output=True,
                text=True,
                cwd=other_cwd,
                env=env,
                timeout=10,
                check=False,
            )

        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}")
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "oss-scout")
        self.assertEqual(lines[0]["result"]["serverInfo"]["version"], "0.2.0")
        tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
        self.assertEqual(
            tool_names,
            ["oss_search", "oss_find_plugins", "oss_inspect", "oss_compare", "oss_check_deps"],
        )
        self.assertFalse(lines[2]["result"]["isError"])
        self.assertEqual(lines[3]["result"], {})

    def test_mcp_search_json_format_and_compare_tool(self) -> None:
        fake_search = {
            "query": "validation",
            "kind": "library",
            "ecosystems": ["npm"],
            "total_found": 1,
            "returned": 1,
            "errors": {},
            "results": [{"name": "zod", "score": 95.0}],
        }
        with mock.patch.object(mcp_server, "run_search", return_value=fake_search):
            resp = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {"name": "oss_search", "arguments": {"query": "validation", "format": "json"}},
                }
            )
        self.assertIsNotNone(resp)
        assert resp is not None
        self.assertFalse(resp["result"]["isError"])
        parsed = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(parsed["results"][0]["name"], "zod")

        fake_compare = {
            "ok": True,
            "count": 2,
            "items": [
                {"target": "npm:zod", "ok": True, "dossier": {"name": "zod", "stars": 38000, "license": "MIT", "license_tier": "permissive", "age": "10d"}, "verdict": "Strong candidate"},
                {"target": "npm:valibot", "ok": True, "dossier": {"name": "valibot", "stars": 7000, "license": "MIT", "license_tier": "permissive", "age": "5d"}, "verdict": "Strong candidate"},
            ],
        }
        with mock.patch.object(mcp_server, "compare_targets", return_value=fake_compare):
            resp2 = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {"name": "oss_compare", "arguments": {"targets": ["npm:zod", "npm:valibot"]}},
                }
            )
        assert resp2 is not None
        self.assertFalse(resp2["result"]["isError"])
        self.assertIn("### OSS Compare (2 candidates)", resp2["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
