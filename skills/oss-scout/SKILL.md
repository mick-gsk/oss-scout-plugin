---
name: oss-scout
description: >-
  Use this skill to rapidly search, inspect, compare, and compose existing open-source libraries,
  CLI tools, self-hosted services, MCP servers, and agent plugins across GitHub, npm, PyPI, Official
  MCP Registry, Crates.io, Docker Hub, Packagist, Maven Central, NuGet, RubyGems, and Go before
  building a non-trivial reusable capability from scratch, or whenever the user asks to find,
  compare, or combine existing OSS tools.
---

# OSS Scout — Fast Open-Source, Plugin & Composition Discovery

Prevent unnecessary reinvention by checking workspace dependencies first, running parallel multi-registry search or multi-part composition, comparing finalists with security/fit checks, and applying a crisp **Adopt / Wrap / Compose / Build** check.

## Workflow

### 1. Check what is already installed locally (monorepo-aware)

Before adding any dependency, recursively scan workspace manifests (`package.json`, `pyproject.toml`, `requirements.txt`, `Cargo.toml`, `go.mod`, `composer.json`, `pom.xml`, `build.gradle`, `*.csproj`) — supports capability queries like `"validation"`, `"date"`, `"http"`, `"pdf"`, `"queue"`, `"auth"`, reports dependency sections, and flags **version drift**:

- **MCP tool**: `oss_check_deps(workspace="<repo_path>", query="<capability_or_name>")`
- **CLI fallback**: `python3 scripts/oss_scout.py deps --workspace "<repo_path>" --query "<capability_or_name>"`

If an installed package already handles the task (or one part of a larger task), reuse it instead of adding a duplicate.

### 2. Search for a single capability — OR compose parts of multiple tools

- **Single focused capability (libraries, CLIs, services, plugins/MCPs)**:
  - **MCP tool**: `oss_search(query="...", kind="library|cli|service|any", language="python|typescript|rust|java|csharp|go|ruby", license_filter="no-copyleft", workspace="<repo_path>")` (optional `format="json"`)
  - **Plugins / MCP servers**: `oss_find_plugins(query="...", limit=8)`
  - **CLI fallback**: `python3 scripts/oss_scout.py search "<query>" --language <lang> --kind <kind> --workspace "<repo_path>" --limit 8`
- **Multi-part problems where combining specific parts of 2–4 tools/plugins is stronger than one monolith**:
  Decompose the problem into crisp building blocks (e.g., *capture/extract* + *validate/transform* + *persist/notify*) and run **`oss_compose`**:
  - **MCP tool**:
    `oss_compose(goal="...", steps=[{"capability": "HTML/browser capture", "query": "playwright mcp", "kind": "plugin"}, {"capability": "Schema validation", "query": "validation", "kind": "library"}, {"capability": "Database writes", "query": "postgres mcp", "kind": "plugin"}], workspace="<repo_path>")`
  - **CLI fallback**:
    `python3 scripts/oss_scout.py compose "<goal>" --step "plugin:playwright mcp" --step "library:validation" --step "plugin:postgres mcp" --workspace "<repo_path>"`
  - `oss_compose` automatically checks whether any building block is already covered by a local workspace dependency (`Reuse local`), searches external registries in parallel for the remaining parts, spots multi-part overlap (if one tool covers 2+ parts), and checks license & runtime boundaries across the combined pieces.

**Tip:** If the first query returns weak hits, retry once with 1–2 common ecosystem synonyms (e.g., `"html to pdf"` -> `"pdf generation headless"` or `"cron job queue"` -> `"postgres job queue"`).

### 3. Inspect or compare the top 2–4 candidates before recommending

Verify maintenance, real adoption, release recency, **OSV.dev CVEs**, **OpenSSF Scorecard**, **npm fit** (TypeScript types, ESM/CJS, direct deps, unpacked size), and license compatibility:

- **Compare 2–4 finalists side-by-side**:
  - **MCP tool**: `oss_compare(targets=["npm:zod", "npm:valibot", "npm:yup"], workspace="<repo_path>")`
  - **CLI fallback**: `python3 scripts/oss_scout.py compare npm:zod npm:valibot npm:yup --workspace "<repo_path>"`
- **Deep-dive one candidate**:
  - **MCP tool**: `oss_inspect(target="owner/repo" | "pypi:<pkg>" | "npm:<pkg>" | "crates:<pkg>" | "maven:<g:a>" | "nuget:<pkg>" | "mcp:<name>", workspace="<repo_path>")`
  - **CLI fallback**: `python3 scripts/oss_scout.py inspect <target> --workspace "<repo_path>"`

### 4. Apply the Adopt vs. Wrap vs. Compose vs. Build decision rubric

Read [references/decision-matrix.md](./references/decision-matrix.md) when a tradeoff is non-obvious (e.g. composing parts of multiple tools vs. one all-in-one tool, license boundaries, CVEs, native addons, or thin wrapper vs. custom build).

Verify against project constraints:
- Does it fit the repository's allowed languages, runtime constraints (`.oss-scout.json`), and architecture boundaries?
- Is it actively maintained (not archived/deprecated, recent releases or commits, no unpatched high/critical CVEs)?
- Is the license compatible (`MIT`, `Apache-2.0`, `BSD`, `ISC` preferred; explicitly flag `GPL`/`AGPL`/`SSPL`)?
- Does it save real complexity (not replacing a 30-line helper with a 50 MB dependency tree or over-complicated glue)?

### 5. Present a compact, actionable recommendation

Give the user a short, actionable summary:
- **Recommendation**: `Adopt`, `Wrap`, `Compose`, or `Build custom` — with a 1-sentence reason.
- **For single-tool choices (max 3 options)**: Name + link, stars/downloads, last update age, license, CVE/OpenSSF status, repo-matched install command, and key tradeoff.
- **For composed solutions**: State **explicitly which concrete part/feature** of each tool/plugin/local library to use, how the parts connect (expected glue/interface boundary), and any license or cross-runtime tradeoffs (plus an all-in-one alternative if one exists).
