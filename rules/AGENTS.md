---
description: Selective Reuse-Before-Build guideline for OSS Scout (triggers only for non-trivial reusable capabilities, never for small glue code or bug fixes).
---

# OSS Scout — Selective Reuse-Before-Build Rule

Before writing a substantial reusable component, tool, integration, or plugin from scratch, check whether a well-maintained open-source solution already exists.

## When TO run OSS Scout automatically

Use the `oss-scout` skill (and its MCP tools `oss_check_deps`, `oss_search`, `oss_find_plugins`, `oss_inspect`, `oss_compare`, `oss_compose` — or `scripts/oss_scout.py` if MCP is unavailable) **before implementing** when the task involves a non-trivial reusable capability (~150+ LOC of non-domain-specific code or complex edge cases), such as:

- Parsers, converters, or extractors (PDF, Markdown, HTML, Office docs, AST, audio/video/image, CSV/Parquet)
- Auth, OAuth, crypto, rate limiting, job queues, schedulers, or state machines
- Search, scraping, browser automation, diffing, or schema validation
- Reusable UI primitives, rich editors, charts, tables, drag-and-drop, or 3D/canvas widgets
- CLI tools, self-hosted services, or **MCP servers, agent plugins, and skills**
- Whenever the user asks "is there a tool/library/plugin for X?" or "don't reinvent the wheel"

## When NOT to run OSS Scout (avoid noise)

Do **not** waste time or add bloat by scouting for:

- Bug fixes, refactors, config changes, tests, or small edits to existing files
- Short glue code or helpers (<100 LOC) that are cleanly solved with the standard library
- Project-specific business logic, domain rules, or proprietary workflows
- Capabilities already covered by a library installed in the workspace (check local deps first)

## Decision discipline

1. **Check local deps first** (`oss_check_deps`) so you do not introduce a second library for the same job (and catch version drift across monorepo packages).
2. **Compose parts when no single tool fits cleanly** (`oss_compose`): For multi-part problems, combine specific focused capabilities from different plugins, libraries, CLIs, and already-installed workspace deps rather than forcing a single bloated monolith — and clearly state *which part* of each tool is used and how they connect.
3. **Respect project boundaries**: Honor the repository's language stack, zero-dependency constraints, `.oss-scout.json` guardrails, and license requirements (flag GPL/AGPL/SSPL explicitly).
4. **Stay concise**: If a strong maintained candidate (or focused combination) fits cleanly, recommend adopting, wrapping, or composing it (with stars/downloads, freshness, CVE/OpenSSF status, license, and repo-matched install command) before building custom code. If nothing fits, proceed with a clean custom implementation without ceremony.
