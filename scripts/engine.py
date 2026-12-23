"""Parallel orchestration, deduplication, ranking, dossier inspection, comparison, and workspace scanning."""

from __future__ import annotations

import concurrent.futures
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from models import Candidate, classify_license, format_age, format_count, normalize_repo_url, score_candidate
from registries import (
    inspect_github_repo,
    inspect_package,
    search_crates,
    search_docker,
    search_github,
    search_github_plugins,
    search_go,
    search_maven,
    search_mcp_registry,
    search_npm,
    search_nuget,
    search_packagist,
    search_pypi,
    search_rubygems,
)
from composer import (
    compose_solution as _compose_solution,
    decompose_goal,
    format_compose_markdown,
)
from workspace import (
    adapt_install_cmd,
    check_policy_violations,
    detect_package_managers,
    load_workspace_policy,
    scan_workspace_deps,
)

ALL_ECOSYSTEMS = (
    "github",
    "npm",
    "pypi",
    "mcp",
    "plugins",
    "crates",
    "docker",
    "packagist",
    "maven",
    "nuget",
    "rubygems",
    "go",
)

__all__ = [
    "ALL_ECOSYSTEMS",
    "compare_targets",
    "compose_solution",
    "decompose_goal",
    "deduplicate_and_rank",
    "detect_package_managers",
    "format_compare_markdown",
    "format_compose_markdown",
    "format_search_markdown",
    "inspect_target",
    "load_workspace_policy",
    "resolve_ecosystems",
    "run_search",
    "scan_workspace_deps",
]


def resolve_ecosystems(
    ecosystems: list[str] | None,
    *,
    kind: str = "any",
    language: str | None = None,
    preferred_ecosystems: list[str] | None = None,
) -> list[str]:
    """Select the most relevant registries for the query kind, language, and optional workspace preferences."""
    if ecosystems:
        return [e.strip().lower() for e in ecosystems if e.strip().lower() in ALL_ECOSYSTEMS]

    lang = (language or "").strip().lower()
    if kind in ("plugin", "mcp"):
        return ["mcp", "plugins", "npm"]
    if kind == "service":
        return ["docker", "github"]
    if kind == "cli":
        return ["github", "crates", "npm", "pypi"]
    if lang in ("python", "py"):
        return ["pypi", "github"]
    if lang in ("typescript", "ts", "javascript", "js", "node"):
        return ["npm", "github"]
    if lang in ("rust", "rs"):
        return ["crates", "github"]
    if lang == "php":
        return ["packagist", "github"]
    if lang in ("java", "kotlin", "kt", "jvm"):
        return ["maven", "github"]
    if lang in ("csharp", "c#", "dotnet", ".net", "fsharp"):
        return ["nuget", "github"]
    if lang in ("ruby", "rb"):
        return ["rubygems", "github"]
    if lang in ("go", "golang"):
        return ["go", "github"]
    if preferred_ecosystems:
        valid = [e.strip().lower() for e in preferred_ecosystems if e.strip().lower() in ALL_ECOSYSTEMS]
        if valid:
            return valid
    if kind == "library":
        return ["github", "npm", "pypi"]
    return ["github", "npm", "pypi", "mcp"]


def _merge_candidates(existing: Candidate, incoming: Candidate) -> Candidate:
    """Merge duplicate candidates sharing the same canonical repository."""
    existing.sources = sorted(set(existing.sources + incoming.sources))
    existing.stars = max(existing.stars, incoming.stars)
    existing.monthly_downloads = max(existing.monthly_downloads, incoming.monthly_downloads)
    existing.dependents = max(existing.dependents, incoming.dependents)
    if not existing.description or len(incoming.description) > len(existing.description):
        existing.description = incoming.description
    if not existing.license or existing.license.lower() == "unknown":
        existing.license = incoming.license
    if not existing.install_cmd and incoming.install_cmd:
        existing.install_cmd = incoming.install_cmd
    if not existing.version and incoming.version:
        existing.version = incoming.version
    if not existing.repo_url and incoming.repo_url:
        existing.repo_url = incoming.repo_url
    if not existing.language and incoming.language:
        existing.language = incoming.language
    if incoming.updated_at and incoming.updated_at > existing.updated_at:
        existing.updated_at = incoming.updated_at
    existing.archived = existing.archived or incoming.archived
    existing.deprecated = existing.deprecated or incoming.deprecated
    existing.topics = sorted(set(existing.topics + incoming.topics))[:10]
    return existing


def deduplicate_and_rank(
    candidates: list[Candidate],
    query: str,
    *,
    limit: int = 10,
    min_stars: int = 0,
    include_archived: bool = False,
    license_filter: str = "any",
    policy: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> list[Candidate]:
    """Merge duplicates across registries, apply license/policy filters, and sort by Scout Score."""
    merged: dict[str, Candidate] = {}
    for cand in candidates:
        key = cand.canonical_key
        if key in merged:
            _merge_candidates(merged[key], cand)
        else:
            merged[key] = cand

    eff_min_stars = max(min_stars, int((policy or {}).get("min_stars") or 0))
    filtered: list[Candidate] = []
    for cand in merged.values():
        if not include_archived and (cand.archived or cand.deprecated):
            continue
        if eff_min_stars > 0 and cand.stars < eff_min_stars and cand.monthly_downloads < eff_min_stars * 50:
            continue
        if license_filter == "permissive" and cand.license_tier != "permissive":
            continue
        if license_filter == "no-copyleft" and cand.license_tier == "copyleft":
            continue
        if policy:
            violations = check_policy_violations(
                {
                    "name": cand.name,
                    "ecosystem": cand.ecosystem,
                    "repo_url": cand.repo_url,
                    "url": cand.url,
                    "license": cand.license,
                    "license_tier": cand.license_tier,
                    "description": cand.description,
                    "topics": cand.topics,
                },
                policy,
            )
            if violations:
                continue
        cand.score = score_candidate(cand, query, now=now)
        filtered.append(cand)

    filtered.sort(key=lambda c: (-c.score, -c.stars, -c.monthly_downloads, c.name.lower()))
    return filtered[:limit]


def run_search(
    query: str,
    *,
    ecosystems: list[str] | None = None,
    kind: str = "any",
    language: str | None = None,
    limit: int = 10,
    min_stars: int = 0,
    include_archived: bool = False,
    license_filter: str = "any",
    workspace: str | Path | None = None,
) -> dict[str, Any]:
    """Execute parallel searches across selected registries and return ranked results."""
    policy = load_workspace_policy(workspace)
    pkg_managers = detect_package_managers(workspace) if workspace else {}
    eff_min_stars = max(min_stars, int(policy.get("min_stars") or 0))

    chosen = resolve_ecosystems(
        ecosystems,
        kind=kind,
        language=language,
        preferred_ecosystems=policy.get("preferred_ecosystems"),
    )
    per_source = max(6, min(limit, 15))
    npm_query = query
    if kind in ("plugin", "mcp") and not any(tok in query.lower() for tok in ("mcp", "plugin", "extension", "skill")):
        npm_query = f"{query} mcp"

    dispatch: dict[str, Callable[[], tuple[list[Candidate], str | None]]] = {
        "github": lambda: search_github(
            query,
            language=language,
            kind=kind if kind != "any" else "library",
            limit=per_source,
            include_archived=include_archived,
            min_stars=eff_min_stars,
        ),
        "npm": lambda: search_npm(npm_query, limit=per_source, kind=kind if kind != "any" else "library"),
        "pypi": lambda: search_pypi(query, limit=per_source, include_archived=include_archived),
        "mcp": lambda: search_mcp_registry(query, limit=per_source),
        "plugins": lambda: search_github_plugins(query, limit=per_source),
        "crates": lambda: search_crates(query, limit=per_source),
        "docker": lambda: search_docker(query, limit=per_source),
        "packagist": lambda: search_packagist(query, limit=per_source),
        "maven": lambda: search_maven(query, limit=per_source),
        "nuget": lambda: search_nuget(query, limit=per_source),
        "rubygems": lambda: search_rubygems(query, limit=per_source),
        "go": lambda: search_go(query, limit=per_source, include_archived=include_archived),
    }

    raw: list[Candidate] = []
    errors: dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(chosen) or 1) as pool:
        future_map = {pool.submit(dispatch[eco]): eco for eco in chosen}
        for fut in concurrent.futures.as_completed(future_map):
            eco = future_map[fut]
            try:
                items, err = fut.result()
                raw.extend(items)
                if err:
                    errors[eco] = err
            except Exception as exc:
                errors[eco] = str(exc)

    now = datetime.now(timezone.utc)
    ranked = deduplicate_and_rank(
        raw,
        query,
        limit=limit,
        min_stars=eff_min_stars,
        include_archived=include_archived,
        license_filter=license_filter,
        policy=policy,
        now=now,
    )

    serialized: list[dict[str, Any]] = []
    for cand in ranked:
        item = cand.to_dict(now=now)
        if pkg_managers and item.get("install_cmd"):
            # Infer package ecosystem from install_cmd prefix when candidate merged with github
            cmd_eco = item["ecosystem"]
            if item["install_cmd"].startswith("npm install "):
                cmd_eco = "npm"
            elif item["install_cmd"].startswith("pip install "):
                cmd_eco = "pypi"
            item["install_cmd"] = adapt_install_cmd(item["install_cmd"], cmd_eco, pkg_managers)
        serialized.append(item)

    payload: dict[str, Any] = {
        "query": query,
        "kind": kind,
        "ecosystems": chosen,
        "total_found": len(raw),
        "returned": len(serialized),
        "errors": errors,
        "results": serialized,
    }
    if pkg_managers:
        payload["package_managers"] = pkg_managers
    if policy:
        payload["policy_active"] = True
    return payload


def _apply_workspace_to_dossier(dossier: dict[str, Any], workspace: str | Path | None) -> dict[str, Any]:
    if not workspace:
        return dossier
    pkg_managers = detect_package_managers(workspace)
    if pkg_managers and dossier.get("install_cmd"):
        dossier["install_cmd"] = adapt_install_cmd(
            str(dossier["install_cmd"]),
            str(dossier.get("ecosystem") or ""),
            pkg_managers,
        )
    policy = load_workspace_policy(workspace)
    if policy:
        violations = check_policy_violations(dossier, policy)
        dossier["policy_violations"] = violations
    return dossier


def inspect_target(target: str, *, workspace: str | Path | None = None) -> dict[str, Any]:
    """Inspect a candidate by `owner/repo`, GitHub URL, `pypi:<pkg>`, `npm:<pkg>`, `crates:<pkg>`, `maven:<g:a>`, `nuget:<pkg>`, or `mcp:<name>`."""
    raw = target.strip()
    if raw.startswith("mcp:"):
        items, err = search_mcp_registry(raw[4:].strip(), limit=3)
        if err or not items:
            return {"ok": False, "target": raw, "error": err or "not_found"}
        dossier = _apply_workspace_to_dossier(items[0].to_dict(), workspace)
        return {"ok": True, "dossier": dossier, "alternatives": [i.to_dict() for i in items[1:]]}

    for prefix in ("pypi:", "npm:", "crates:", "packagist:", "go:", "rubygems:", "maven:", "nuget:"):
        if raw.lower().startswith(prefix):
            eco = prefix[:-1]
            pkg = raw[len(prefix) :].strip()
            info, err = inspect_package(eco, pkg)
            if info:
                info = _apply_workspace_to_dossier(info, workspace)
            return {"ok": info is not None, "target": raw, "dossier": info, "error": err}

    repo_key = normalize_repo_url(raw)
    if repo_key.startswith("github.com/"):
        slug = repo_key.removeprefix("github.com/")
        info, err = inspect_github_repo(slug)
        if info:
            info["license_tier"] = classify_license(info.get("license"))
            info["age"] = format_age(info.get("pushed_at"))
            info = _apply_workspace_to_dossier(info, workspace)
        return {"ok": info is not None, "target": raw, "dossier": info, "error": err}

    if "/" in raw and " " not in raw:
        info, err = inspect_github_repo(raw)
        if info:
            info["license_tier"] = classify_license(info.get("license"))
            info["age"] = format_age(info.get("pushed_at"))
            info = _apply_workspace_to_dossier(info, workspace)
        return {"ok": info is not None, "target": raw, "dossier": info, "error": err}

    return {"ok": False, "target": raw, "error": "Target must be owner/repo, GitHub URL, or <eco>:<package>"}


def _verdict_for_dossier(dossier: dict[str, Any]) -> str:
    """Compute a concise decision verdict (Adopt / Caution / Avoid) from health, security, and policy signals."""
    reasons: list[str] = []
    avoid = False

    if dossier.get("archived") or dossier.get("deprecated"):
        avoid = True
        reasons.append("archived/deprecated")

    violations = dossier.get("policy_violations") or []
    if violations:
        avoid = True
        reasons.append(f"policy: {', '.join(violations[:2])}")

    osv = (dossier.get("security") or {}).get("osv") or {}
    cve_count = osv.get("count")
    max_sev = str(osv.get("max_severity") or "")
    if isinstance(cve_count, int) and cve_count > 0:
        if max_sev in ("CRITICAL", "HIGH"):
            avoid = True
        reasons.append(f"{cve_count} CVE ({max_sev or 'advisory'})")

    if dossier.get("license_tier") == "copyleft":
        reasons.append("copyleft license")

    npm_meta = dossier.get("npm") if isinstance(dossier.get("npm"), dict) else {}
    if npm_meta.get("has_native_addon"):
        reasons.append("native addon")

    if avoid:
        return f"Avoid ({'; '.join(reasons)})"
    if reasons:
        return f"Caution ({'; '.join(reasons)})"

    stars = int(dossier.get("stars") or 0)
    dl = int(dossier.get("monthly_downloads") or 0)
    if stars >= 500 or dl >= 50_000:
        return "Strong candidate"
    return "Viable (verify fit)"


def compare_targets(targets: list[str], *, workspace: str | Path | None = None) -> dict[str, Any]:
    """Inspect 2-4 candidates in parallel and build a structured side-by-side comparison."""
    cleaned = [t.strip() for t in targets if t and t.strip()][:6]
    if not cleaned:
        return {"ok": False, "error": "At least one target is required", "items": []}

    results_by_target: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(cleaned)) as pool:
        future_map = {pool.submit(inspect_target, t, workspace=workspace): t for t in cleaned}
        for fut in concurrent.futures.as_completed(future_map):
            t = future_map[fut]
            try:
                results_by_target[t] = fut.result()
            except Exception as exc:
                results_by_target[t] = {"ok": False, "target": t, "error": str(exc)}

    items: list[dict[str, Any]] = []
    for t in cleaned:
        res = results_by_target[t]
        dossier = res.get("dossier") if res.get("ok") else None
        entry: dict[str, Any] = {
            "target": t,
            "ok": bool(res.get("ok")),
            "error": res.get("error"),
            "dossier": dossier,
            "verdict": _verdict_for_dossier(dossier) if isinstance(dossier, dict) else f"Error ({res.get('error') or 'lookup failed'})",
        }
        items.append(entry)

    payload: dict[str, Any] = {
        "ok": any(item["ok"] for item in items),
        "count": len(items),
        "items": items,
    }
    if workspace:
        pms = detect_package_managers(workspace)
        if pms:
            payload["package_managers"] = pms
        if load_workspace_policy(workspace):
            payload["policy_active"] = True
    return payload


def compose_solution(
    goal: str,
    *,
    steps: list[str | dict[str, Any]] | None = None,
    kind: str = "any",
    language: str | None = None,
    license_filter: str = "any",
    min_stars: int = 0,
    per_step_limit: int = 3,
    workspace: str | Path | None = None,
) -> dict[str, Any]:
    """Compose a multi-part solution by combining focused capabilities from local deps, libraries, CLIs, and plugins/MCPs."""
    return _compose_solution(
        goal,
        steps=steps,
        search_fn=run_search,
        kind=kind,
        language=language,
        license_filter=license_filter,
        min_stars=min_stars,
        per_step_limit=per_step_limit,
        workspace=workspace,
    )


def format_compare_markdown(payload: dict[str, Any]) -> str:
    """Format an `oss_compare` payload into a compact side-by-side decision matrix."""
    items = payload.get("items") or []
    if not items:
        return f"### OSS Compare\n\nComparison failed: {payload.get('error', 'no targets')}"

    lines = [
        f"### OSS Compare ({len(items)} candidates)",
        "",
        "| Candidate | Adoption | Freshness | License | CVEs (OSV) | OpenSSF | Size / Deps | TS / Format | Verdict |",
        "| --- | --- | --- | --- | --- | ---: | --- | --- | --- |",
    ]
    for item in items:
        target = item["target"]
        d = item.get("dossier")
        if not item.get("ok") or not isinstance(d, dict):
            lines.append(f"| `{target}` | - | - | - | - | - | - | - | {item.get('verdict', 'Error')} |")
            continue

        name = d.get("name") or target
        url = d.get("url") or ""
        name_cell = f"[{name}]({url})" if url else f"`{name}`"

        adoption_parts: list[str] = []
        if d.get("stars"):
            adoption_parts.append(f"★ {format_count(d['stars'])}")
        if d.get("monthly_downloads"):
            adoption_parts.append(f"{format_count(d['monthly_downloads'])}/mo")
        adoption_cell = " / ".join(adoption_parts) if adoption_parts else "n/a"

        ver = d.get("version") or (d.get("github") or {}).get("latest_release") or d.get("latest_release") or ""
        age = d.get("age") or "?"
        freshness_cell = f"{age}" + (f" (`{ver}`)" if ver else "")

        lic = d.get("license") or "unknown"
        if d.get("license_tier") == "copyleft":
            lic = f"⚠️ {lic}"

        sec = d.get("security") if isinstance(d.get("security"), dict) else {}
        osv = sec.get("osv") if isinstance(sec.get("osv"), dict) else {}
        if osv.get("checked"):
            cnt = osv.get("count", 0)
            if cnt == 0:
                osv_cell = "0"
            else:
                sev = osv.get("max_severity") or ""
                osv_cell = f"⚠️ {cnt}" + (f" ({sev})" if sev and sev != "UNKNOWN" else "")
        else:
            osv_cell = "-"

        sc = sec.get("openssf_scorecard") if isinstance(sec.get("openssf_scorecard"), dict) else {}
        sc_cell = f"{sc['score']}/10" if sc.get("available") and sc.get("score") is not None else "-"

        npm_meta = d.get("npm") if isinstance(d.get("npm"), dict) else {}
        if npm_meta:
            size_str = npm_meta.get("unpacked_size") or "-"
            deps_cnt = npm_meta.get("direct_dependencies")
            footprint_cell = f"{size_str} / {deps_cnt} deps" if deps_cnt is not None else size_str
            ts_str = npm_meta.get("typescript_types") or "-"
            fmt_str = npm_meta.get("module_format") or "-"
            ts_cell = f"{ts_str} / {fmt_str}"
        else:
            footprint_cell = "-"
            ts_cell = "-"

        verdict_cell = str(item.get("verdict") or "").replace("|", "/")
        lines.append(
            f"| {name_cell} | {adoption_cell} | {freshness_cell} | {lic} | {osv_cell} | {sc_cell} | "
            f"{footprint_cell} | {ts_cell} | {verdict_cell} |"
        )

    install_cmds = [
        (item["dossier"].get("name") or item["target"], item["dossier"].get("install_cmd"))
        for item in items
        if item.get("ok") and isinstance(item.get("dossier"), dict) and item["dossier"].get("install_cmd")
    ]
    if install_cmds:
        lines.append("")
        lines.append("**Install commands:** " + " · ".join(f"`{cmd}`" for _, cmd in install_cmds))
    if payload.get("policy_active"):
        lines.append("_Evaluated against repo `.oss-scout.json` policy._")
    return "\n".join(lines)


def format_search_markdown(payload: dict[str, Any]) -> str:
    """Format search results as a compact, scannable Markdown table."""
    results = payload.get("results") or []
    header = (
        f"### OSS Scout: `{payload.get('query', '')}` "
        f"(ecosystems: {', '.join(payload.get('ecosystems') or [])} | shown: {len(results)}/{payload.get('total_found', 0)})"
    )
    if not results:
        errs = payload.get("errors") or {}
        err_note = f"\nRegistry notes: {errs}" if errs else ""
        return f"{header}\n\nNo matching maintained candidates found.{err_note}"

    lines = [
        header,
        "",
        "| Score | Candidate | Sources | Stars | Dl/mo | Age | License | Install / Endpoint | Summary |",
        "| ---: | --- | --- | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for item in results:
        lic = item["license"]
        if item["license_tier"] == "copyleft":
            lic = f"⚠️ {lic}"
        desc = (item.get("description") or "").replace("|", "/").replace("\n", " ")[:95]
        install = (item.get("install_cmd") or "").replace("|", "/")
        name_link = f"[{item['name']}]({item['url']})" if item.get("url") else item["name"]
        has_metrics = item.get("metrics_available", True)
        stars_cell = format_count(item["stars"]) if has_metrics else "n/a"
        dl_cell = format_count(item["monthly_downloads"]) if has_metrics else "n/a"
        if not has_metrics:
            desc = f"[no metrics] {desc}".strip()
        install_cell = f"`{install}`" if install else "-"
        lines.append(
            f"| {item['score']} | {name_link} | {','.join(item['sources'])} | "
            f"{stars_cell} | {dl_cell} | "
            f"{item['age']} | {lic} | {install_cell} | {desc} |"
        )
    notes: list[str] = []
    if payload.get("policy_active"):
        notes.append("filtered by repo `.oss-scout.json`")
    if payload.get("package_managers"):
        pms = ", ".join(f"{k}={v}" for k, v in sorted(payload["package_managers"].items()))
        notes.append(f"detected package managers: {pms}")
    if notes:
        lines.append("")
        lines.append(f"_Workspace: {' | '.join(notes)}_")
    if payload.get("errors"):
        lines.append("")
        lines.append(f"_Partial registry warnings: {payload['errors']}_")
    return "\n".join(lines)
