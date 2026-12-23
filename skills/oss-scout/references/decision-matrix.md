# OSS Scout — Adopt vs. Wrap vs. Compose vs. Build Decision Matrix

Use this rubric to make fast, defensible build-vs-buy decisions without over-engineering.

## Decision outcomes

| Outcome | When to choose it |
| --- | --- |
| **Adopt directly** | Mature, actively maintained, permissive license, fits repo stack, solves >=80% of the requirement cleanly. |
| **Adopt behind a thin adapter (Wrap)** | Great core capability, but API is noisy, opinionated, or you want swap-ability / strict domain types. |
| **Compose (Combine parts)** | No single tool covers the full goal cleanly (or an all-in-one framework is bloated); combining specific focused parts of 2–3 tools/plugins/local deps with thin glue solves the problem faster and cleaner. |
| **Use as CLI / Service / MCP** | Strong standalone binary, Docker container, or MCP server avoids polluting your app's runtime dependency tree. |
| **Build custom** | Requirement is <100 LOC of stdlib code, strictly domain-specific, or all candidates are unmaintained / license-incompatible / bloated. |

## Composing multiple tools & partial reuse

When proposing a combination via `oss_compose`:

- **Be specific about parts, not just names**: Name the exact capability taken from each tool (e.g., *browser DOM capture from Plugin A* + *already-installed `zod` schema validation in this repo* + *SQL write tool from Plugin B*), and describe the thin glue connecting them.
- **Prefer local + external hybrids**: Reuse libraries already in the workspace for parts they already cover, and add external tools only for genuine gaps.
- **Weigh consolidation vs. modularity**: If one well-maintained candidate cleanly covers multiple parts without heavy bloat, mention it alongside the modular stack so the user can choose fewer moving parts vs. best-of-breed components.
- **Check boundaries**: Keep copyleft CLIs/services/MCPs isolated behind process/network boundaries (still watch `AGPL` for SaaS), and avoid mixing two different language runtimes in-process unless bridged via CLI, HTTP, or MCP.
- **Don't over-compose**: If gluing 3 tools together requires more adapter/state code than writing one clean module, recommend `Build custom` or a single focused tool instead.

## Maintenance & quality signals

- **Healthy**: Updated within last 12 months (or stable mature library with low issue churn), not archived, clear release tags, real adoption (stars, downloads, or dependent repos), zero unpatched high/critical OSV CVEs.
- **Caution**: No commits/releases for >2 years, single-maintainer experimental `0.0.x`, native addon requirements on restricted laptops, or massive transitive dependency footprint for a tiny task.
- **Reject**: Archived, deprecated/yanked, unpatched critical/high CVEs, or incompatible license.

## License quick reference

| Tier | Examples | Default guidance |
| --- | --- | --- |
| **Permissive** | `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `Unlicense` | Safe default for commercial SaaS & closed/open repos. |
| **Weak copyleft** | `MPL-2.0`, `LGPL-2.1`, `LGPL-3.0`, `EPL-2.0` | Usually safe as an unmodified library dependency; check dynamic linking / file-level disclosure rules. |
| **Strong copyleft / source-available** | `GPL-*`, `AGPL-*`, `SSPL`, `BSL/BUSL` | **Always flag explicitly** (`⚠️`) before adopting; often safe as a separate CLI/service tool depending on license (watch `AGPL` for SaaS). |
| **Unknown / No license** | Missing `LICENSE` / `NOASSERTION` | Treat as "all rights reserved" until verified in the repository. |
