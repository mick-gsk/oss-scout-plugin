# OSS Scout — Antigravity Plugin

Stop reinventing the wheel. **OSS Scout** is a zero-dependency Antigravity plugin that searches open-source libraries, CLI tools, self-hosted services, MCP servers, and agent plugins across **7 registries in parallel** — and guides agents to reuse proven solutions **only when it genuinely makes sense** (no noisy checks on tiny helpers or bug fixes).

## What's Inside

- **Zero-Dependency Stdio MCP Server** (`mcp_config.json` → `scripts/mcp_server.py`, Python 3.10+ stdlib only):
  - `oss_search` — Parallel search across **GitHub, npm, PyPI, Official MCP Registry, Crates.io, Docker Hub, and Packagist** with cross-registry deduplication, freshness & adoption scoring (0–100), and automatic license risk tagging (`MIT`/`Apache`/`BSD` vs. `⚠️ GPL/AGPL/SSPL`).
  - `oss_find_plugins` — Dedicated search for **MCP servers, Antigravity/Claude/Gemini plugins, agent skills, and extensions**.
  - `oss_inspect` — Deep health dossier for a candidate (`owner/repo`, `pypi:<pkg>`, `npm:<pkg>`, `crates:<pkg>`, `mcp:<name>`): stars, monthly downloads, dependent repos, latest release, last activity age, archived/deprecated status, and license tier.
  - `oss_check_deps` — Scans local workspace manifests (`package.json`, `pyproject.toml`, `requirements.txt`, `Cargo.toml`, `go.mod`) first so you don't add a second library for something already installed.
- **Standalone CLI** (`scripts/oss_scout.py`) — Identical capabilities from any terminal or agent without MCP.
- **Selective Rule** (`rules/AGENTS.md`) — Low-noise Reuse-Before-Build heuristic that triggers only for non-trivial reusable capabilities (~150+ LOC infrastructure, parsers, auth, UI primitives, plugins/MCPs) and explicitly skips bug fixes, refactors, glue code, and project-specific business logic.
- **Progressive-Disclosure Skill** (`skills/oss-scout/SKILL.md` + `references/decision-matrix.md`) — Loaded on demand with search playbooks and an Adopt / Wrap / Build decision rubric.

## Installation

### Option 1: Global (active across all your projects)

```bash
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/mick-gsk/oss-scout-plugin.git ~/.gemini/config/plugins/oss-scout
```

### Option 2: Per-Repository (shared with your team)

Clone or add as a submodule inside `.agents/plugins/`:

```bash
mkdir -p .agents/plugins
git clone https://github.com/mick-gsk/oss-scout-plugin.git .agents/plugins/oss-scout
```

Or register a local checkout in `.agents/plugins.json`:

```json
{
  "entries": [
    { "path": "~/plugins", "include_only": ["oss-scout"] }
  ]
}
```

### Prerequisites & Rate Limits

- **Python 3.10+** — zero pip installs required (100% Python standard library).
- **Cross-platform MCP launcher (`scripts/launch_mcp.mjs`)** — `mcp_config.json` uses Node.js (zero npm packages) to auto-detect a working Python 3.10+ binary (`python3` → `python` → `py -3` on Windows), avoiding the broken Microsoft Store `python3.exe` alias. If you run without Node.js, point `mcp_config.json` directly at your Python 3.10+ executable.
- **GitHub rate limits**: Works out of the box without any token. If `gh` CLI is logged in (`gh auth status`) or `GITHUB_TOKEN` / `GH_TOKEN` is set, OSS Scout automatically uses authenticated GitHub API limits and caches responses for 10 minutes.

## CLI Quickstart

```bash
# Search libraries & tools across ecosystems
python3 scripts/oss_scout.py search "pdf table extraction" --language python

# Search MCP servers, agent plugins & skills
python3 scripts/oss_scout.py plugins "postgres"

# Inspect a specific candidate in depth
python3 scripts/oss_scout.py inspect pypi:pdfplumber
python3 scripts/oss_scout.py inspect owner/repo

# Check what is already installed in a workspace
python3 scripts/oss_scout.py deps --workspace /path/to/repo --query pdf
```

## Disabling / Toggling

Control activation per machine in `~/.gemini/config/config.json`:

```json
{
  "plugins": {
    "oss-scout": { "enabled": false }
  }
}
```

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
