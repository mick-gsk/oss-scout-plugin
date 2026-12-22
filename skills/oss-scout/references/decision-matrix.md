# OSS Scout — Adopt vs. Wrap vs. Build Decision Matrix

Use this rubric to make fast, defensible build-vs-buy decisions without over-engineering.

## Decision outcomes

| Outcome | When to choose it |
| --- | --- |
| **Adopt directly** | Mature, actively maintained, permissive license, fits repo stack, solves >=80% of the requirement cleanly. |
| **Adopt behind a thin adapter (Wrap)** | Great core capability, but API is noisy, opinionated, or you want swap-ability / strict domain types. |
| **Use as CLI / Service / MCP** | Strong standalone binary, Docker container, or MCP server avoids polluting your app's runtime dependency tree. |
| **Build custom** | Requirement is <100 LOC of stdlib code, strictly domain-specific, or all candidates are unmaintained / license-incompatible / bloated. |

## Maintenance & quality signals

- **Healthy**: Updated within last 12 months (or stable mature library with low issue churn), not archived, clear release tags, real adoption (stars, downloads, or dependent repos).
- **Caution**: No commits/releases for >2 years, single-maintainer experimental `0.0.x`, or massive transitive dependency footprint for a tiny task.
- **Reject**: Archived, deprecated/yanked, security-sensitive with abandoned CVE triage, or incompatible license.

## License quick reference

| Tier | Examples | Default guidance |
| --- | --- | --- |
| **Permissive** | `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `Unlicense` | Safe default for commercial SaaS & closed/open repos. |
| **Weak copyleft** | `MPL-2.0`, `LGPL-2.1`, `LGPL-3.0`, `EPL-2.0` | Usually safe as an unmodified library dependency; check dynamic linking / file-level disclosure rules. |
| **Strong copyleft / source-available** | `GPL-*`, `AGPL-*`, `SSPL`, `BSL/BUSL` | **Always flag explicitly** (`⚠️`) before adopting; often safe as a separate CLI/service tool depending on license (watch `AGPL` for SaaS). |
| **Unknown / No license** | Missing `LICENSE` / `NOASSERTION` | Treat as "all rights reserved" until verified in the repository. |
