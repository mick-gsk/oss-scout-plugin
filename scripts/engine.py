"""Parallel orchestration, deduplication, ranking, dossier inspection, and local dependency scanning."""

from __future__ import annotations

import concurrent.futures
import json
import re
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
    search_mcp_registry,
    search_npm,
    search_packagist,
    search_pypi,
)

ALL_ECOSYSTEMS = ("github", "npm", "pypi", "mcp", "plugins", "crates", "docker", "packagist")


def resolve_ecosystems(
    ecosystems: list[str] | None,
    *,
    kind: str = "any",
    language: str | None = None,
) -> list[str]:
    """Select the most relevant registries for the query kind and language."""
    if ecosystems:
        return [e.strip().lower() for e in ecosystems if e.strip().lower() in ALL_ECOSYSTEMS]

    lang = (language or "").strip().lower()
    if kind in ("plugin", "mcp"):
        return ["mcp", "plugins", "npm"]
    if kind == "service":
        return ["docker", "github"]
    if kind == "cli":
        base = ["github", "crates", "npm", "pypi"]
        return base
    if lang in ("python", "py"):
        return ["pypi", "github"]
    if lang in ("typescript", "ts", "javascript", "js", "node"):
        return ["npm", "github"]
    if lang in ("rust", "rs"):
        return ["crates", "github"]
    if lang == "php":
        return ["packagist", "github"]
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
    now: datetime | None = None,
) -> list[Candidate]:
    """Merge duplicates across registries, apply filters, and sort by Scout Score."""
    merged: dict[str, Candidate] = {}
    for cand in candidates:
        key = cand.canonical_key
        if key in merged:
            _merge_candidates(merged[key], cand)
        else:
            merged[key] = cand

    filtered: list[Candidate] = []
    for cand in merged.values():
        if not include_archived and (cand.archived or cand.deprecated):
            continue
        if min_stars > 0 and cand.stars < min_stars and cand.monthly_downloads < min_stars * 50:
            continue
        if license_filter == "permissive" and cand.license_tier != "permissive":
            continue
        if license_filter == "no-copyleft" and cand.license_tier == "copyleft":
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
) -> dict[str, Any]:
    """Execute parallel searches across selected registries and return ranked results."""
    chosen = resolve_ecosystems(ecosystems, kind=kind, language=language)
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
            min_stars=min_stars,
        ),
        "npm": lambda: search_npm(npm_query, limit=per_source, kind=kind if kind != "any" else "library"),
        "pypi": lambda: search_pypi(query, limit=per_source, include_archived=include_archived),
        "mcp": lambda: search_mcp_registry(query, limit=per_source),
        "plugins": lambda: search_github_plugins(query, limit=per_source),
        "crates": lambda: search_crates(query, limit=per_source),
        "docker": lambda: search_docker(query, limit=per_source),
        "packagist": lambda: search_packagist(query, limit=per_source),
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
        min_stars=min_stars,
        include_archived=include_archived,
        license_filter=license_filter,
        now=now,
    )
    return {
        "query": query,
        "kind": kind,
        "ecosystems": chosen,
        "total_found": len(raw),
        "returned": len(ranked),
        "errors": errors,
        "results": [c.to_dict(now=now) for c in ranked],
    }


def inspect_target(target: str) -> dict[str, Any]:
    """Inspect a candidate by `owner/repo`, GitHub URL, `pypi:<pkg>`, `npm:<pkg>`, `crates:<pkg>`, or `mcp:<name>`."""
    raw = target.strip()
    if raw.startswith("mcp:"):
        items, err = search_mcp_registry(raw[4:].strip(), limit=3)
        if err or not items:
            return {"ok": False, "target": raw, "error": err or "not_found"}
        return {"ok": True, "dossier": items[0].to_dict(), "alternatives": [i.to_dict() for i in items[1:]]}

    for prefix in ("pypi:", "npm:", "crates:", "packagist:", "go:", "rubygems:"):
        if raw.lower().startswith(prefix):
            eco = prefix[:-1]
            pkg = raw[len(prefix) :].strip()
            info, err = inspect_package(eco, pkg)
            return {"ok": info is not None, "dossier": info, "error": err}

    repo_key = normalize_repo_url(raw)
    if repo_key.startswith("github.com/"):
        slug = repo_key.removeprefix("github.com/")
        info, err = inspect_github_repo(slug)
        if info:
            info["license_tier"] = classify_license(info.get("license"))
            info["age"] = format_age(info.get("pushed_at"))
        return {"ok": info is not None, "dossier": info, "error": err}

    if "/" in raw and " " not in raw:
        info, err = inspect_github_repo(raw)
        if info:
            info["license_tier"] = classify_license(info.get("license"))
            info["age"] = format_age(info.get("pushed_at"))
        return {"ok": info is not None, "dossier": info, "error": err}

    return {"ok": False, "target": raw, "error": "Target must be owner/repo, GitHub URL, or <eco>:<package>"}


def scan_workspace_deps(workspace: str | Path, query: str = "") -> dict[str, Any]:
    """Scan local manifests (package.json, pyproject.toml, requirements.txt, Cargo.toml, go.mod) for existing deps."""
    root = Path(workspace).resolve()
    deps: list[dict[str, str]] = []
    if not root.exists():
        return {"workspace": str(root), "error": "workspace_not_found", "dependencies": []}

    manifests = _find_manifests(root)
    for manifest in manifests:
        deps.extend(_parse_manifest(manifest, root))

    tokens = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) >= 2]
    if tokens:
        deps = [d for d in deps if any(tok in d["name"].lower() for tok in tokens)]

    dedup: dict[tuple[str, str], dict[str, str]] = {}
    for dep in deps:
        dedup[(dep["ecosystem"], dep["name"].lower())] = dep
    ordered = sorted(dedup.values(), key=lambda d: (d["ecosystem"], d["name"].lower()))
    return {"workspace": str(root), "query": query, "count": len(ordered), "dependencies": ordered}


def _find_manifests(root: Path) -> list[Path]:
    names = ("package.json", "pyproject.toml", "requirements.txt", "Cargo.toml", "go.mod")
    found: list[Path] = []
    for name in names:
        direct = root / name
        if direct.is_file():
            found.append(direct)
        for child in root.glob(f"*/*/{name}"):
            if "node_modules" not in child.parts and ".venv" not in child.parts:
                found.append(child)
        for child in root.glob(f"*/{name}"):
            if "node_modules" not in child.parts and ".venv" not in child.parts:
                found.append(child)
    return sorted(set(found))[:25]


def _parse_manifest(path: Path, root: Path) -> list[dict[str, str]]:
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.name == "package.json":
        return _parse_package_json(text, rel)
    if path.name == "requirements.txt":
        return _parse_requirements(text, rel)
    if path.name == "pyproject.toml":
        return _parse_pyproject(text, rel)
    if path.name == "Cargo.toml":
        return _parse_cargo(text, rel)
    if path.name == "go.mod":
        return _parse_gomod(text, rel)
    return []


def _parse_package_json(text: str, rel: str) -> list[dict[str, str]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    out: list[dict[str, str]] = []
    for sec in ("dependencies", "devDependencies"):
        for name, ver in (data.get(sec) or {}).items():
            out.append({"ecosystem": "npm", "name": str(name), "spec": str(ver), "source": rel})
    return out


def _parse_requirements(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for line in text.splitlines():
        clean = line.split("#", 1)[0].strip()
        if not clean or clean.startswith("-"):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)(.*)$", clean)
        if match:
            out.append({"ecosystem": "pypi", "name": match.group(1), "spec": match.group(2).strip(), "source": rel})
    return out


def _parse_pyproject(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for match in re.finditer(r'["\']([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*([<>=!~][^"\']*)?["\']', text):
        name = match.group(1)
        if name.lower() in ("python", "requires-python") or "." in name:
            continue
        if match.group(2):
            out.append({"ecosystem": "pypi", "name": name, "spec": match.group(2).strip(), "source": rel})
    return out


def _parse_cargo(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    in_deps = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_deps = "dependencies" in stripped.lower()
            continue
        if in_deps and "=" in stripped and not stripped.startswith("#"):
            name, spec = stripped.split("=", 1)
            out.append({"ecosystem": "crates", "name": name.strip(), "spec": spec.strip()[:40], "source": rel})
    return out


def _parse_gomod(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for match in re.finditer(r"^\s*([a-z0-9.-]+\.[a-z]{2,}/\S+)\s+(v\S+)", text, re.MULTILINE):
        out.append({"ecosystem": "go", "name": match.group(1), "spec": match.group(2), "source": rel})
    return out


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
        install = (item.get("install_cmd") or "").replace("|", "/")[:42]
        name_link = f"[{item['name']}]({item['url']})" if item.get("url") else item["name"]
        lines.append(
            f"| {item['score']} | {name_link} | {','.join(item['sources'])} | "
            f"{format_count(item['stars'])} | {format_count(item['monthly_downloads'])} | "
            f"{item['age']} | {lic} | `{install}` | {desc} |"
        )
    if payload.get("errors"):
        lines.append("")
        lines.append(f"_Partial registry warnings: {payload['errors']}_")
    return "\n".join(lines)
