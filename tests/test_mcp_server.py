"""End-to-end tests for plugin metadata and stdio MCP server protocol."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPluginAndMcpServer(unittest.TestCase):
    def test_plugin_manifest_and_structure(self) -> None:
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "oss-scout")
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
        tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
        self.assertEqual(tool_names, ["oss_search", "oss_find_plugins", "oss_inspect", "oss_check_deps"])
        self.assertFalse(lines[2]["result"]["isError"])
        self.assertEqual(lines[3]["result"], {})


if __name__ == "__main__":
    unittest.main()
