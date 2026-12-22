---
name: oss-scout
description: >-
  Use this skill to rapidly search and evaluate existing open-source libraries, CLI tools,
  self-hosted services, MCP servers, and agent plugins across GitHub, npm, PyPI, the Official
  MCP Registry, Crates.io, Docker Hub, and Packagist before building a non-trivial reusable
  capability from scratch, or whenever the user asks to find an existing OSS tool or plugin.
---

# OSS Scout — Fast Open-Source & Plugin Discovery

Prevent unnecessary reinvention by running one parallel multi-registry search and applying a crisp **Adopt / Wrap / Build** check.

## Workflow

### 1. Check what is already installed locally

Before adding any dependency, scan the current workspace manifests (`package.json`, `pyproject.toml`, `requirements.txt`, `Cargo.toml`, `go.mod`):

- **MCP tool**: `oss_check_deps(workspace="<repo_path>", query="<keyword>")`
- **CLI fallback**: `python3 scripts/oss_scout.py deps --workspace "<repo_path>" --query "<keyword>"`

If an installed package already handles the task, reuse it instead of adding a duplicate.

### 2. Run a focused multi-registry search

Phrase the query by **problem/capability** (2–4 crisp keywords), not internal project jargon.

- **General libraries, CLIs, or services**:
  - **MCP tool**: `oss_search(query="...", kind="library|cli|service|any", language="python|typescript|rust", license_filter="no-copyleft")`
  - **CLI fallback**: `python3 scripts/oss_scout.py search "<query>" --language <lang> --kind <kind> --limit 8`
- **MCP servers, agent plugins, skills, or editor extensions**:
  - **MCP tool**: `oss_find_plugins(query="...", limit=8)`
  - **CLI fallback**: `python3 scripts/oss_scout.py plugins "<query>" --limit 8`

**Tip:** If the first query returns weak hits, retry once with 1–2 common ecosystem synonyms (e.g., `"html to pdf"` -> `"pdf generation headless"` or `"cron job queue"` -> `"postgres job queue"`).

### 3. Inspect the top 1–2 candidates before recommending

Verify maintenance, real adoption, release recency, and license compatibility:

- **MCP tool**: `oss_inspect(target="owner/repo")` or `oss_inspect(target="pypi:<pkg>")` / `oss_inspect(target="npm:<pkg>")` / `oss_inspect(target="crates:<pkg>")` / `oss_inspect(target="mcp:<name>")`
- **CLI fallback**: `python3 scripts/oss_scout.py inspect <target>`

### 4. Apply the Adopt vs. Wrap vs. Build decision rubric

Read [references/decision-matrix.md](./references/decision-matrix.md) when a tradeoff is non-obvious (e.g. license risk, heavy transitive dependencies, or thin wrapper vs. custom build).

Verify against project constraints:
- Does it fit the repository's allowed languages and architecture boundaries?
- Is it actively maintained (not archived/deprecated, recent releases or commits)?
- Is the license compatible (`MIT`, `Apache-2.0`, `BSD`, `ISC` preferred; explicitly flag `GPL`/`AGPL`/`SSPL`)?
- Does it save real complexity (not replacing a 30-line helper with a 50 MB dependency tree)?

### 5. Present a compact recommendation

Give the user a short, actionable summary (max 3 candidates):
- **Recommendation**: `Adopt`, `Wrap`, or `Build custom` — with a 1-sentence reason.
- **Top options**: Name + link, stars/downloads, last update age, license, install command, and key tradeoff.
