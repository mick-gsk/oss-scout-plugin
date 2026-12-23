"""Multi-part solution composition: decompose a goal, match local + external pieces, and check integration boundaries."""

from __future__ import annotations

import concurrent.futures
import re
from pathlib import Path
from typing import Any, Callable

from models import format_count, normalize_repo_url
from workspace import (
    detect_package_managers,
    load_workspace_policy,
    match_scanned_deps,
    scan_workspace_deps,
)

_LEADING_FILLER_RE = re.compile(
    r"^(?:i want to|we need to|need to|build a|create a|implement|ich möchte|wir brauchen|erstelle|baue)\s+",
    re.IGNORECASE,
)

_PIPELINE_SPLIT_RE = re.compile(
    r"\s*(?:->|=>|→|\+|;|\band\s+then\b|\bund\s+dann\b|\bthen\b|\bdann\b)\s*",
    re.IGNORECASE,
)

_CONJUNCTION_SPLIT_RE = re.compile(
    r"\s*(?:,\s*|\s+(?:and|und|sowie)\s+)\s*",
    re.IGNORECASE,
)

_VALID_KINDS = frozenset({"any", "library", "cli", "plugin", "mcp", "service"})

_RUNTIME_GROUPS = {
    "npm": "node/js",
    "pypi": "python",
    "crates": "rust",
    "packagist": "php",
    "maven": "jvm",
    "nuget": "dotnet",
    "rubygems": "ruby",
    "go": "go",
}


def _infer_step_kind(text: str, default_kind: str) -> str:
    if default_kind != "any":
        return default_kind
    low = text.lower()
    if any(tok in low for tok in ("mcp", "plugin", "extension", "skill")):
        return "plugin"
    if any(tok in low for tok in ("docker", "container", "self-hosted", "daemon", "microservice")):
        return "service"
    if re.search(r"\bcli\b|\bcommand[- ]line\b", low):
        return "cli"
    return "any"


def decompose_goal(
    goal: str,
    *,
    default_kind: str = "any",
    default_language: str | None = None,
) -> list[dict[str, Any]]:
    """Heuristically split a composite problem statement into 1-5 searchable sub-capabilities."""
    cleaned = _LEADING_FILLER_RE.sub("", (goal or "").strip()).strip(" .")
    if not cleaned:
        return []

    raw_parts = [p.strip(" .,") for p in _PIPELINE_SPLIT_RE.split(cleaned) if p.strip(" .,")]
    if len(raw_parts) == 1:
        sub_parts = [p.strip(" .,") for p in _CONJUNCTION_SPLIT_RE.split(cleaned) if p.strip(" .,")]
        if len(sub_parts) >= 2 and all(len(p.split()) >= 1 and len(p) >= 3 for p in sub_parts):
            raw_parts = sub_parts

    steps: list[dict[str, Any]] = []
    for part in raw_parts[:5]:
        steps.append(
            {
                "capability": part,
                "query": part,
                "kind": _infer_step_kind(part, default_kind),
                "language": default_language,
                "ecosystems": None,
            }
        )
    return steps


def normalize_steps(
    goal: str,
    steps: list[str | dict[str, Any]] | None,
    *,
    default_kind: str = "any",
    default_language: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize explicit composition steps or auto-decompose `goal` when steps are omitted."""
    if not steps:
        return decompose_goal(goal, default_kind=default_kind, default_language=default_language)

    normalized: list[dict[str, Any]] = []
    for item in steps[:6]:
        if isinstance(item, str):
            text = item.strip()
            if not text:
                continue
            normalized.append(
                {
                    "capability": text,
                    "query": text,
                    "kind": _infer_step_kind(text, default_kind),
                    "language": default_language,
                    "ecosystems": None,
                }
            )
        elif isinstance(item, dict):
            cap = str(item.get("capability") or item.get("role") or item.get("query") or "").strip()
            q = str(item.get("query") or cap).strip()
            if not q:
                continue
            raw_kind = str(item.get("kind") or "").strip().lower()
            kind = raw_kind if raw_kind in _VALID_KINDS else _infer_step_kind(f"{cap} {q}", default_kind)
            lang = str(item.get("language") or "").strip() or default_language
            ecos = item.get("ecosystems") if isinstance(item.get("ecosystems"), list) else None
            normalized.append(
                {
                    "capability": cap or q,
                    "query": q,
                    "kind": kind,
                    "language": lang,
                    "ecosystems": ecos,
                }
            )
    return normalized


def _candidate_identity(item: dict[str, Any]) -> str:
    repo_key = normalize_repo_url(str(item.get("repo_url") or item.get("url") or ""))
    if repo_key:
        return f"repo:{repo_key}"
    return f"{str(item.get('ecosystem') or '').lower()}:{str(item.get('name') or '').lower().strip()}"


def _integration_mode(item: dict[str, Any]) -> str:
    kind = str(item.get("kind") or "").lower()
    eco = str(item.get("ecosystem") or "").lower()
    if kind in ("mcp", "plugin") or eco in ("mcp", "plugins"):
        return "MCP / Plugin"
    if kind == "service" or eco == "docker":
        return "Service / Container"
    if kind == "cli":
        return "CLI tool"
    return "Library"


def _build_integration_notes(
    step_plans: list[dict[str, Any]],
    unified: list[dict[str, Any]],
) -> list[str]:
    notes: list[str] = []
    local_count = sum(1 for s in step_plans if s["mode"] == "Reuse local")
    ext_selected = [s for s in step_plans if s["mode"] != "Reuse local" and s.get("selected")]
    custom_count = sum(1 for s in step_plans if s["mode"] == "Build custom")

    if local_count > 0 and ext_selected:
        notes.append(
            f"Hybrid reuse: {local_count} part(s) already covered by local workspace dependencies; "
            f"only {len(ext_selected)} new external piece(s) required."
        )
    elif local_count == len(step_plans) and local_count > 0:
        notes.append("All sub-capabilities are already covered by locally installed dependencies — wire them with thin glue code instead of adding packages.")

    if custom_count > 0:
        notes.append(f"{custom_count} part(s) had no strong maintained OSS hit — keep those parts as small custom glue code.")

    # License boundary check across selected external pieces
    copyleft_libs: list[str] = []
    copyleft_isolated: list[str] = []
    for s in ext_selected:
        sel = s["selected"]
        if sel.get("license_tier") == "copyleft":
            label = f"{sel['name']} ({sel.get('license', 'copyleft')})"
            if s["mode"] in ("MCP / Plugin", "Service / Container", "CLI tool"):
                copyleft_isolated.append(label)
            else:
                copyleft_libs.append(label)
    if copyleft_libs:
        notes.append(
            f"⚠️ License boundary: in-process library {', '.join(copyleft_libs)} uses strong copyleft — "
            f"verify compatibility with your repo license or swap for a permissive alternative."
        )
    if copyleft_isolated:
        notes.append(
            f"⚠️ License notice: {', '.join(copyleft_isolated)} uses copyleft — running it behind a separate "
            f"process/MCP/service boundary reduces in-process coupling (still check AGPL obligations for SaaS)."
        )

    # Cross-runtime check across in-process libraries
    lib_runtimes: dict[str, list[str]] = {}
    for s in ext_selected:
        if s["mode"] == "Library":
            eco = str(s["selected"].get("ecosystem") or "").lower()
            rt = _RUNTIME_GROUPS.get(eco)
            if rt:
                lib_runtimes.setdefault(rt, []).append(str(s["selected"]["name"]))
    if len(lib_runtimes) > 1:
        summary = ", ".join(f"{rt}: {', '.join(pkgs)}" for rt, pkgs in sorted(lib_runtimes.items()))
        notes.append(
            f"Cross-runtime boundary detected ({summary}) — connect different runtimes via CLI/MCP/HTTP "
            f"or constrain `language` so all in-process libraries share one stack."
        )

    # Multi-part overlap note
    if unified:
        top = unified[0]
        notes.append(
            f"Consolidation option: `{top['name']}` appeared across {len(top['covers'])} parts "
            f"({', '.join(top['covers'])}) — consider whether adopting it alone is simpler than combining separate tools."
        )

    # Wiring handoff summary
    if len(step_plans) >= 2:
        chain = " -> ".join(
            f"{s['capability']} [{s['selected']['name'] if s.get('selected') else 'custom'}]"
            for s in step_plans
        )
        notes.append(f"Suggested wiring flow: {chain}.")

    return notes


def compose_solution(
    goal: str,
    *,
    steps: list[str | dict[str, Any]] | None = None,
    search_fn: Callable[..., dict[str, Any]],
    kind: str = "any",
    language: str | None = None,
    license_filter: str = "any",
    min_stars: int = 0,
    per_step_limit: int = 3,
    workspace: str | Path | None = None,
) -> dict[str, Any]:
    """Decompose a goal into sub-capabilities, match local deps & external tools in parallel, and synthesize a composition blueprint."""
    norm_steps = normalize_steps(goal, steps, default_kind=kind, default_language=language)
    if not norm_steps:
        return {"ok": False, "goal": goal, "error": "Goal or steps must be non-empty", "steps": []}

    limit = max(1, min(int(per_step_limit or 3), 5))
    local_deps: list[dict[str, Any]] = []
    pkg_managers: dict[str, str] = {}
    policy_active = False

    if workspace:
        ws_scan = scan_workspace_deps(workspace)
        if not ws_scan.get("error"):
            local_deps = ws_scan.get("dependencies") or []
            pkg_managers = ws_scan.get("package_managers") or detect_package_managers(workspace)
        policy_active = bool(load_workspace_policy(workspace))

    search_results: dict[int, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(norm_steps)) as pool:
        fut_map = {
            pool.submit(
                search_fn,
                step["query"],
                ecosystems=step["ecosystems"],
                kind=step["kind"],
                language=step["language"],
                limit=max(limit, 3),
                min_stars=min_stars,
                license_filter=license_filter,
                workspace=workspace,
            ): idx
            for idx, step in enumerate(norm_steps)
        }
        for fut in concurrent.futures.as_completed(fut_map):
            idx = fut_map[fut]
            try:
                search_results[idx] = fut.result()
            except Exception as exc:
                search_results[idx] = {"results": [], "errors": {"compose": str(exc)}}

    # Track candidates appearing across multiple sub-capabilities (multi-part overlap)
    overlap_index: dict[str, dict[str, Any]] = {}
    step_plans: list[dict[str, Any]] = []
    errors: dict[str, Any] = {}

    for idx, step in enumerate(norm_steps):
        cap = step["capability"]
        res = search_results.get(idx) or {}
        if res.get("errors"):
            errors[cap] = res["errors"]

        ext_candidates = (res.get("results") or [])[:limit]
        for cand in ext_candidates:
            cid = _candidate_identity(cand)
            if cid not in overlap_index:
                overlap_index[cid] = {
                    "name": cand.get("name") or "",
                    "url": cand.get("url") or "",
                    "ecosystem": cand.get("ecosystem") or "",
                    "license": cand.get("license") or "unknown",
                    "install_cmd": cand.get("install_cmd") or "",
                    "covers": [],
                }
            if cap not in overlap_index[cid]["covers"]:
                overlap_index[cid]["covers"].append(cap)

        local_hits = match_scanned_deps(local_deps, f"{cap} {step['query']}", workspace) if (workspace and local_deps) else []
        if local_hits:
            best_local = local_hits[0]
            selected: dict[str, Any] | None = {
                "name": best_local["name"],
                "ecosystem": best_local["ecosystem"],
                "spec": best_local.get("spec") or "",
                "source": best_local.get("source") or "",
                "has_drift": bool(best_local.get("has_drift")),
                "match_reason": best_local.get("match_reason") or "name",
                "license": "installed",
                "license_tier": "installed",
            }
            mode = "Reuse local"
            role_note = f"Use already-installed `{best_local['name']}` ({best_local['ecosystem']}) for {cap}"
            alternatives = ext_candidates[: max(1, limit - 1)]
        elif ext_candidates:
            top = ext_candidates[0]
            selected = top
            mode = _integration_mode(top)
            role_note = f"Use `{top['name']}` ({mode}) specifically for: {cap}"
            alternatives = ext_candidates[1:limit]
        else:
            selected = None
            mode = "Build custom"
            role_note = f"No strong maintained OSS match — implement lightweight custom logic for: {cap}"
            alternatives = []

        step_plans.append(
            {
                "capability": cap,
                "query": step["query"],
                "kind": step["kind"],
                "mode": mode,
                "role_note": role_note,
                "selected": selected,
                "alternatives": alternatives,
                "local_matches": local_hits[:3],
            }
        )

    unified = [
        info for info in overlap_index.values() if len(info["covers"]) >= 2
    ]
    unified.sort(key=lambda x: (-len(x["covers"]), x["name"].lower()))

    integration_notes = _build_integration_notes(step_plans, unified)

    install_cmds: list[str] = []
    for sp in step_plans:
        sel = sp.get("selected")
        if sp["mode"] != "Reuse local" and isinstance(sel, dict) and sel.get("install_cmd"):
            cmd = str(sel["install_cmd"])
            if cmd not in install_cmds:
                install_cmds.append(cmd)

    payload: dict[str, Any] = {
        "ok": True,
        "goal": goal,
        "step_count": len(step_plans),
        "steps": step_plans,
        "unified_candidates": unified[:3],
        "integration_notes": integration_notes,
        "install_commands": install_cmds,
        "errors": errors,
    }
    if pkg_managers:
        payload["package_managers"] = pkg_managers
    if policy_active:
        payload["policy_active"] = True
    return payload


def format_compose_markdown(payload: dict[str, Any]) -> str:
    """Format an `oss_compose` payload as a concise, actionable composition blueprint."""
    if not payload.get("ok"):
        return f"### OSS Compose\n\nComposition failed: {payload.get('error', 'unknown error')}"

    steps = payload.get("steps") or []
    lines = [
        f"### OSS Compose: `{payload.get('goal', '')}` ({len(steps)} building blocks)",
        "",
        "| Building Block | Mode | Selected Tool / Plugin | Specific Part / Role | Signals & License | Alternatives |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for sp in steps:
        cap = sp["capability"].replace("|", "/")
        mode = sp["mode"]
        sel = sp.get("selected")
        if mode == "Reuse local" and isinstance(sel, dict):
            tool_cell = f"**{sel['name']}** (`{sel['spec']}`)"
            drift_tag = " ⚠️ drift" if sel.get("has_drift") else ""
            sig_cell = f"local `{sel['ecosystem']}` ({sel.get('source', '')}){drift_tag}"
        elif isinstance(sel, dict):
            url = sel.get("url") or ""
            tool_cell = f"[{sel['name']}]({url})" if url else f"**{sel['name']}**"
            parts: list[str] = []
            if sel.get("stars"):
                parts.append(f"★ {format_count(sel['stars'])}")
            if sel.get("monthly_downloads"):
                parts.append(f"{format_count(sel['monthly_downloads'])}/mo")
            if not parts and not sel.get("metrics_available", True):
                parts.append("no metrics")
            lic = sel.get("license") or "unknown"
            if sel.get("license_tier") == "copyleft":
                lic = f"⚠️ {lic}"
            parts.append(lic)
            if sel.get("age"):
                parts.append(str(sel["age"]))
            sig_cell = " · ".join(parts)
        else:
            tool_cell = "_Custom glue_"
            sig_cell = "-"

        role_cell = str(sp.get("role_note") or "").replace("|", "/")
        alts = [f"`{a['name']}`" for a in (sp.get("alternatives") or [])[:2]]
        alt_cell = ", ".join(alts) if alts else "-"
        lines.append(f"| {cap} | {mode} | {tool_cell} | {role_cell} | {sig_cell} | {alt_cell} |")

    unified = payload.get("unified_candidates") or []
    if unified:
        lines.append("")
        lines.append("**Multi-part overlap (fewer moving parts option):**")
        for u in unified:
            link = f"[{u['name']}]({u['url']})" if u.get("url") else f"`{u['name']}`"
            lines.append(f"- {link} ({u['license']}) covers: {', '.join(u['covers'])}")

    notes = payload.get("integration_notes") or []
    if notes:
        lines.append("")
        lines.append("**Integration & Boundary Notes:**")
        for note in notes:
            lines.append(f"- {note}")

    cmds = payload.get("install_commands") or []
    if cmds:
        lines.append("")
        lines.append("**Install / Setup Commands:** " + " · ".join(f"`{c}`" for c in cmds))

    if payload.get("policy_active"):
        lines.append("_Filtered against repo `.oss-scout.json` policy._")
    if payload.get("errors"):
        lines.append(f"_Partial registry warnings: {payload['errors']}_")

    return "\n".join(lines)
