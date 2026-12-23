# OSS Scout — Universal AI Coding Agent Plugin & MCP Server

Stop reinventing the wheel. **OSS Scout** is a zero-dependency **MCP server, Agent Skill, `AGENTS.md` rule, and CLI** that works with **any AI coding agent** (Claude Code, OpenAI Codex, Cursor, VS Code / GitHub Copilot, Windsurf, Cline, Roo Code, Zed, OpenCode, Claude Desktop, Antigravity, Gemini CLI, or any MCP/CLI-capable agent).

It searches, inspects, and compares open-source libraries, CLI tools, self-hosted services, MCP servers, and agent plugins across **11+ registries in parallel** — and guides agents to reuse proven solutions **only when it genuinely makes sense** (no noisy checks on tiny helpers or bug fixes).

## What's Inside

- **Zero-Dependency Stdio MCP Server** (`scripts/mcp_server.py` + cross-platform launcher `scripts/launch_mcp.mjs`, Python 3.10+ stdlib only):
  - `oss_search` — Parallel search across **GitHub, npm, PyPI, Official MCP Registry, Crates.io, Docker Hub, Packagist, Maven Central, NuGet, RubyGems, and Go** with cross-registry deduplication, word-boundary relevance scoring, workspace package-manager detection (`pnpm`/`yarn`/`bun`/`uv`/`poetry`), `.oss-scout.json` policy filtering, optional `format: "markdown" | "json"`, and automatic license risk tagging (`MIT`/`Apache`/`BSD` vs. `⚠️ GPL/AGPL/SSPL`).
  - `oss_find_plugins` — Dedicated search for **MCP servers, AI coding agent plugins, agent skills, and editor/framework extensions**.
  - `oss_inspect` — Deep health & supply-chain dossier (`owner/repo`, `pypi:<pkg>`, `npm:<pkg>`, `crates:<pkg>`, `maven:<g:a>`, `nuget:<pkg>`, `mcp:<name>`): stars, monthly downloads, latest release, **OSV.dev CVEs**, **OpenSSF Scorecard**, and for npm packages **TypeScript types, ESM/CJS format, direct deps, unpacked size, and native-addon flags**.
  - `oss_compare` — Runs `oss_inspect` in parallel for 2–4 candidates and returns a compact side-by-side decision matrix (adoption, freshness, license, CVEs, OpenSSF, footprint, TS/ESM fit, and verdict).
  - `oss_compose` — Decomposes a multi-part goal into 2–5 building blocks and proposes **effective combinations of specific parts** from existing plugins, MCP servers, libraries, CLIs, and already-installed workspace dependencies — including multi-part overlap detection and license/runtime boundary checks.
  - `oss_check_deps` — Recursive monorepo-aware manifest scanner (`package.json`, `pyproject.toml`, `requirements.txt`, `Cargo.toml`, `go.mod`, `composer.json`, `pom.xml`, `build.gradle`, `*.csproj`) with directory pruning, `pnpm-workspace.yaml` / `workspaces` awareness, dependency section separation, **version drift detection**, and **capability/synonym matching** (`validation`, `date`, `http`, `pdf`, `queue`, `auth`, plus local `node_modules` descriptions).
- **Standalone CLI** (`scripts/oss_scout.py`) — Identical capabilities (`search`, `plugins`, `inspect`, `compare`, `compose`, `deps`, `config`) from any terminal or agent without MCP.
- **Cross-Agent Standards Bundled**:
  - **Open Agent Skill** (`skills/oss-scout/SKILL.md` + `references/decision-matrix.md`) — Progressive-disclosure workflow compatible with Claude Code, Codex, Cursor, VS Code/Copilot, Antigravity, Gemini CLI, OpenCode, Windsurf, and other Agent Skills clients.
  - **Selective Reuse-Before-Build Rule** (`AGENTS.md` + `rules/AGENTS.md`) — Triggers only for non-trivial reusable capabilities (~150+ LOC infrastructure, parsers, auth, UI primitives, plugins/MCPs) and skips bug fixes, refactors, glue code, and domain logic.
  - **Native Manifests Included** — `.claude-plugin/plugin.json` + `.mcp.json` (Claude Code), `.codex-plugin/plugin.json` (OpenAI Codex), `.cursor-plugin/plugin.json` (Cursor), `plugin.json` + `mcp_config.json` (Antigravity / Portable Agent Plugins), and `gemini-extension.json` (Gemini CLI).

## Installation (Any Coding Agent)

Clone the repository anywhere on your machine (no `pip install`, no `npm install`, no admin rights needed):

```bash
git clone https://github.com/mick-gsk/oss-scout-plugin.git ~/oss-scout-plugin
```

### Generate a ready-to-paste MCP config for your agent

```bash
# Generic mcpServers JSON (Cursor, Windsurf, Claude Desktop, Cline, Roo Code, ...)
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client generic

# Specific client formats:
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client vscode      # .vscode/mcp.json (VS Code / Copilot)
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client codex       # ~/.codex/config.toml (OpenAI Codex)
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client claude-code # Claude Code CLI commands
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client zed         # Zed settings.json
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client opencode    # opencode.json

# Without Node.js (point directly to python3):
python3 ~/oss-scout-plugin/scripts/oss_scout.py config --client generic --python
```

### Per-Agent Setup Quick Reference

| Agent / Editor | Native Plugin / MCP Setup | Skills & Rules |
| --- | --- | --- |
| **Claude Code** | `claude --plugin-dir ~/oss-scout-plugin` (or `claude mcp add --transport stdio oss-scout -- node ~/oss-scout-plugin/scripts/launch_mcp.mjs`) | Loaded automatically via `.claude-plugin/plugin.json` + `.mcp.json` |
| **OpenAI Codex** | Load plugin via `.codex-plugin/plugin.json` or paste `oss_scout.py config --client codex` into `~/.codex/config.toml` | `skills/oss-scout/SKILL.md` + `AGENTS.md` |
| **Cursor** | Load plugin via `.cursor-plugin/plugin.json` or paste `oss_scout.py config --client cursor` into `~/.cursor/mcp.json` (or `.cursor/mcp.json`) | Copy/symlink `skills/oss-scout` into `.cursor/skills/` or use `AGENTS.md` |
| **VS Code / GitHub Copilot** | Paste `oss_scout.py config --client vscode` into `.vscode/mcp.json` | Copy/symlink `skills/oss-scout` into `.github/skills/` or reference `AGENTS.md` |
| **Windsurf / Cline / Roo Code / Claude Desktop** | Paste `oss_scout.py config --client generic` into your client's MCP JSON config | Optional: include `AGENTS.md` in rules / custom instructions |
| **Zed / OpenCode** | Paste `oss_scout.py config --client zed` (or `--client opencode`) | `AGENTS.md` + `skills/oss-scout/SKILL.md` |
| **Antigravity** | Clone into `~/.gemini/config/plugins/oss-scout` (global) or `.agents/plugins/oss-scout` (per-repo) | Loaded automatically via `plugin.json` + `mcp_config.json` + `rules/AGENTS.md` |
| **Gemini CLI** | `gemini extensions install https://github.com/mick-gsk/oss-scout-plugin` | Loaded automatically via `gemini-extension.json` |
| **Any Shell / Custom Agent (No MCP)** | Call `python3 ~/oss-scout-plugin/scripts/oss_scout.py <command>` directly | Feed `skills/oss-scout/SKILL.md` or `AGENTS.md` as agent instructions |

### Prerequisites, Rate Limits & Corporate Environments

- **Python 3.10+** — zero pip installs required (100% Python standard library), no admin privileges required.
- **Cross-platform MCP launcher (`scripts/launch_mcp.mjs`)** — Uses pure Node.js (zero npm packages) to self-locate `scripts/mcp_server.py` from any working directory and auto-detect a working Python 3.10+ binary (`python3` → `python` → `py -3` on Windows, skipping the broken Microsoft Store `python3.exe` alias). Without Node.js, launch `python3 /path/to/scripts/mcp_server.py` directly (`--python`).
- **GitHub rate limits & WSL**: Works out of the box without any token. If `gh` (or `gh.exe` under WSL) is logged in or `GITHUB_TOKEN` / `GH_TOKEN` is set, OSS Scout automatically uses authenticated limits, caches responses for 10 minutes, and reports `X-RateLimit-Reset` / `Retry-After` clearly on 403/429 responses.
- **Corporate Proxies & Custom CAs**: Python `urllib` honors `HTTPS_PROXY` / `HTTP_PROXY` / `NO_PROXY` and `SSL_CERT_FILE` (or `SSL_CERT_DIR`). For the Node.js MCP launcher behind a TLS-inspecting proxy, set `NODE_EXTRA_CA_CERTS` to your corporate CA bundle.

### Optional Repo Policy (`.oss-scout.json`)

Place an optional `.oss-scout.json` at your repository root to enforce team guardrails automatically during `search`, `inspect`, and `compare`:

```json
{
  "blocked_licenses": ["GPL", "AGPL", "SSPL"],
  "preferred_ecosystems": ["npm", "github"],
  "min_stars": 100,
  "runtime_constraints": ["browser-safe", "no-native-addons"],
  "blocked_packages": ["moment", "request"]
}
```

## CLI Quickstart

```bash
# Check what is already installed in a monorepo (including capability match & drift)
python3 scripts/oss_scout.py deps --workspace /path/to/repo --query validation

# Search libraries & tools across ecosystems (adapts install_cmd to repo lockfile)
python3 scripts/oss_scout.py search "pdf table extraction" --language python

# Compare 2-4 candidates side-by-side (CVEs, OpenSSF, size, TS types)
python3 scripts/oss_scout.py compare npm:zod npm:valibot npm:yup

# Compose parts of multiple tools/plugins + already-installed workspace deps
python3 scripts/oss_scout.py compose "capture web tables, validate schema, and save to postgres" \
  --step "plugin:playwright mcp" --step "library:validation" --step "plugin:postgres mcp" --workspace /path/to/repo

# Inspect a specific candidate in depth
python3 scripts/oss_scout.py inspect npm:zod
python3 scripts/oss_scout.py inspect owner/repo

# Search MCP servers, agent plugins & skills
python3 scripts/oss_scout.py plugins "postgres"
```

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
