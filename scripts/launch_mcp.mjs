/**
 * Cross-platform stdio MCP launcher for OSS Scout.
 *
 * Resolves a working Python 3.10+ interpreter across Windows, macOS, and Linux,
 * automatically skipping the dead Microsoft Store `python3.exe` alias on Windows.
 * Never writes to stdout so JSON-RPC stdio framing stays intact.
 */

import { spawn, spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const root =
  process.env.PLUGIN_ROOT ||
  process.env.CLAUDE_PLUGIN_ROOT ||
  process.env.GEMINI_EXTENSION_PATH ||
  path.resolve(scriptDir, "..");
const serverPath = path.join(root, "scripts", "mcp_server.py");

const candidates =
  process.platform === "win32"
    ? [
        ["python3", []],
        ["python", []],
        ["py", ["-3"]],
      ]
    : [
        ["python3", []],
        ["python", []],
      ];

const probeCode =
  "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)";

function resolvePython() {
  for (const [cmd, prefix] of candidates) {
    const res = spawnSync(cmd, [...prefix, "-c", probeCode], {
      stdio: "ignore",
      windowsHide: true,
    });
    if (!res.error && res.status === 0) {
      return [cmd, prefix];
    }
  }
  return null;
}

const resolved = resolvePython();
if (!resolved) {
  process.stderr.write(
    "oss-scout: Could not find a working Python 3.10+ interpreter (tried: " +
      candidates.map(([c, p]) => [c, ...p].join(" ")).join(", ") +
      ").\n",
  );
  process.exit(1);
}

const [pyCmd, pyPrefix] = resolved;
const bootstrap =
  "import os, runpy, sys; " +
  "p = sys.argv[1]; " +
  "sys.path.insert(0, os.path.dirname(p)); " +
  "runpy.run_path(p, run_name='__main__')";

const child = spawn(pyCmd, [...pyPrefix, "-c", bootstrap, serverPath], {
  stdio: "inherit",
  env: {
    ...process.env,
    PYTHONUTF8: process.env.PYTHONUTF8 || "1",
  },
  windowsHide: true,
});

for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => {
    if (!child.killed) child.kill(sig);
  });
}

child.on("error", (err) => {
  process.stderr.write(`oss-scout: Failed to start ${pyCmd}: ${err.message}\n`);
  process.exit(1);
});

child.on("exit", (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exit(code ?? 0);
});
