# OSS Scout — Antigravity Plugin

Stop reinventing the wheel. **OSS Scout** is a zero-dependency Antigravity plugin that searches, inspects, and compares open-source libraries, CLI tools, self-hosted services, MCP servers, and agent plugins across **11+ registries in parallel** — and guides agents to reuse proven solutions **only when it genuinely makes sense** (no noisy checks on tiny helpers or bug fixes).

## What's Inside

- **Zero-Dependency Stdio MCP Server** (`mcp_config.json` → `scripts/mcp_server.py`, Python 3.10+ stdlib only):
  - `oss_search` — Parallel search across **GitHub, npm, PyPI, Official MCP Registry, Crates.io, Docker Hub, Packagist, Maven Central, NuGet, RubyGems, and Go** with cross-registry deduplication, word-boundary relevance scoring, workspace package-manager detection (`pnpm`/`yarn`/`bun`/`uv`/`poetry`), `.oss-scout.json` policy filtering, optional `format: "markdown" | "json"`, and automatic license risk tagging (`MIT`/`Apache`/`BSD` vs. `⚠️ GPL/AGPL/SSPL`).
  - `oss_find_plugins` — Dedicated search for **MCP servers, Antigravity/Claude/Gemini plugins, agent skills, and extensions**.
  - `oss_inspect` — Deep health & supply-chain dossier (`owner/repo`, `pypi:<pkg>`, `npm:<pkg>`, `crates:<pkg>`, `maven:<g:a>`, `nuget:<pkg>`, `mcp:<name>`): stars, monthly downloads, latest release, **OSV.dev CVEs**, **OpenSSF Scorecard**, and for npm packages **TypeScript types, ESM/CJS format, direct deps, unpacked size, and native-addon flags**.
  - `oss_compare` — Runs `oss_inspect` in parallel for 2–4 candidates and returns a compact side-by-side decision matrix (adoption, freshness, license, CVEs, OpenSSF, footprint, TS/ESM fit, and verdict).
  - `oss_check_deps` — Recursive monorepo-aware manifest scanner (`package.json`, `pyproject.toml`, `requirements.txt`, `Cargo.toml`, `go.mod`, `composer.json`, `pom.xml`, `build.gradle`, `*.csproj`) with directory pruning, `pnpm-workspace.yaml` / `workspaces` awareness, dependency section separation, **version drift detection**, and **capability/synonym matching** (`validation`, `date`, `http`, `pdf`, `queue`, `auth`, plus local `node_modules` descriptions).
- **Standalone CLI** (`scripts/oss_scout.py`) — Identical capabilities (`search`, `plugins`, `inspect`, `compare`, `deps`) from any terminal or agent without MCP.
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

### Prerequisites, Rate Limits & Corporate Environments

- **Python 3.10+** — zero pip installs required (100% Python standard library), no admin privileges required.
- **Cross-platform MCP launcher (`scripts/launch_mcp.mjs`)** — `mcp_config.json` uses Node.js (zero npm packages) to auto-detect a working Python 3.10+ binary (`python3` → `python` → `py -3` on Windows), avoiding the broken Microsoft Store `python3.exe` alias.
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

# Inspect a specific candidate in depth
python3 scripts/oss_scout.py inspect npm:zod
python3 scripts/oss_scout.py inspect owner/repo

# Search MCP servers, agent plugins & skills
python3 scripts/oss_scout.py plugins "postgres"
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
