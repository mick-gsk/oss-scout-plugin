"""Registry search and inspection adapters (GitHub, npm, PyPI, MCP, Crates, Docker, Packagist)."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from http_client import fetch_gh_api, fetch_json
from models import Candidate, normalize_repo_url


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _github_item_to_candidate(item: dict[str, Any], *, ecosystem: str = "github", kind: str = "library") -> Candidate:
    full_name = str(item.get("full_name") or item.get("name") or "")
    lic_obj = item.get("license") or {}
    lic = str(lic_obj.get("spdx_id") or lic_obj.get("name") or "")
    if lic == "NOASSERTION":
        lic = ""
    repo_url = str(item.get("html_url") or "")
    return Candidate(
        name=full_name,
        ecosystem=ecosystem,
        url=repo_url,
        repo_url=repo_url,
        homepage=str(item.get("homepage") or ""),
        description=str(item.get("description") or "").strip(),
        language=str(item.get("language") or ""),
        license=lic,
        stars=_safe_int(item.get("stargazers_count")),
        updated_at=str(item.get("pushed_at") or item.get("updated_at") or ""),
        archived=bool(item.get("archived")),
        topics=[str(t) for t in (item.get("topics") or [])],
        sources=[ecosystem],
        kind=kind,
    )


_QUERY_FILLERS = frozenset(
    {"a", "an", "and", "for", "from", "in", "level", "lib", "library", "of", "on", "or", "simple", "the", "to", "tool", "with"}
)


def _github_search_once(
    query: str,
    *,
    language: str | None = None,
    topics: list[str] | None = None,
    kind: str = "library",
    limit: int = 8,
    include_archived: bool = False,
    min_stars: int = 0,
) -> tuple[list[Candidate], str | None]:
    parts = [query.strip()]
    if language:
        parts.append(f"language:{language.strip()}")
    if topics:
        for topic in topics:
            parts.append(f"topic:{topic.strip()}")
    if not include_archived:
        parts.append("archived:false")
    if min_stars > 0:
        parts.append(f"stars:>={min_stars}")
    q_encoded = urllib.parse.quote(" ".join(parts))
    endpoint = f"search/repositories?q={q_encoded}&sort=stars&order=desc&per_page={min(limit, 20)}"
    data, err = fetch_gh_api(endpoint)
    if err or not isinstance(data, dict):
        return [], err or "github_empty"
    items = data.get("items") or []
    return [_github_item_to_candidate(item, kind=kind) for item in items[:limit]], None


def search_github(
    query: str,
    *,
    language: str | None = None,
    topics: list[str] | None = None,
    kind: str = "library",
    limit: int = 8,
    include_archived: bool = False,
    min_stars: int = 0,
) -> tuple[list[Candidate], str | None]:
    """Search GitHub repositories, relaxing over-constrained 4+ word queries when hits are sparse."""
    primary, err = _github_search_once(
        query,
        language=language,
        topics=topics,
        kind=kind,
        limit=limit,
        include_archived=include_archived,
        min_stars=min_stars,
    )
    tokens = [t for t in re.findall(r"[a-zA-Z0-9_+-]+", query) if t.lower() not in _QUERY_FILLERS]
    top_stars = max((c.stars for c in primary), default=0)
    if len(tokens) >= 4 and top_stars < 200 and not any(op in query for op in ("OR", "topic:", "in:")):
        relaxed_q = " ".join(tokens[-2:])
        extra, _ = _github_search_once(
            relaxed_q,
            language=language,
            topics=topics,
            kind=kind,
            limit=limit,
            include_archived=include_archived,
            min_stars=min_stars,
        )
        return (primary + extra)[: limit * 2], err if not (primary or extra) else None
    return primary, err


def search_npm(query: str, *, limit: int = 8, kind: str = "library") -> tuple[list[Candidate], str | None]:
    """Search the public npm registry."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://registry.npmjs.org/-/v1/search?text={q_encoded}&size={min(limit, 20)}"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "npm_empty"
    out: list[Candidate] = []
    for obj in (data.get("objects") or [])[:limit]:
        pkg = obj.get("package") or {}
        name = str(pkg.get("name") or "")
        if not name:
            continue
        links = pkg.get("links") or {}
        dl = obj.get("downloads") or {}
        repo = str(links.get("repository") or "")
        npm_url = str(links.get("npm") or f"https://www.npmjs.com/package/{name}")
        out.append(
            Candidate(
                name=name,
                ecosystem="npm",
                url=npm_url,
                repo_url=repo,
                homepage=str(links.get("homepage") or ""),
                install_cmd=f"npm install {name}",
                description=str(pkg.get("description") or "").strip(),
                language="TypeScript/JavaScript",
                license=str(pkg.get("license") or ""),
                version=str(pkg.get("version") or ""),
                monthly_downloads=_safe_int(dl.get("monthly")),
                dependents=_safe_int(obj.get("dependents")),
                updated_at=str(pkg.get("date") or obj.get("updated") or ""),
                topics=[str(k) for k in (pkg.get("keywords") or [])[:8]],
                sources=["npm"],
                kind=kind,
            )
        )
    return out, None


def _lookup_ecosystems_pkg(registry: str, pkg_name: str, ecosystem: str, install_prefix: str) -> Candidate | None:
    slug = urllib.parse.quote(pkg_name.strip().lower())
    url = f"https://packages.ecosyste.ms/api/v1/registries/{registry}/packages/{slug}"
    data, err = fetch_json(url, timeout=6.0)
    if err or not isinstance(data, dict) or not data.get("name"):
        return None
    licenses = data.get("normalized_licenses") or []
    lic = str(licenses[0]) if licenses else str(data.get("licenses") or "")
    name = str(data["name"])
    dl = _safe_int(data.get("downloads"))
    period = str(data.get("downloads_period") or "")
    monthly = dl * 4 if period == "last-week" else dl
    return Candidate(
        name=name,
        ecosystem=ecosystem,
        url=str(data.get("registry_url") or ""),
        repo_url=str(data.get("repository_url") or ""),
        homepage=str(data.get("homepage") or ""),
        install_cmd=f"{install_prefix} {name}",
        description=str(data.get("description") or "").strip(),
        language="Python" if ecosystem == "pypi" else "",
        license=lic,
        version=str(data.get("latest_release_number") or ""),
        monthly_downloads=monthly,
        dependents=_safe_int(data.get("dependent_packages_count")) + _safe_int(data.get("dependent_repos_count")),
        updated_at=str(data.get("latest_release_published_at") or data.get("updated_at") or ""),
        deprecated=str(data.get("status") or "").lower() in ("deprecated", "yanked"),
        topics=[str(k) for k in (data.get("keywords_array") or [])[:8]],
        sources=[ecosystem],
        kind="library",
    )


def search_pypi(query: str, *, limit: int = 8, include_archived: bool = False) -> tuple[list[Candidate], str | None]:
    """Search Python/PyPI packages via exact ecosyste.ms lookup + GitHub Python search."""
    candidates: list[Candidate] = []
    tokens = [t for t in re.split(r"[^a-zA-Z0-9_-]+", query.strip()) if t]
    if 1 <= len(tokens) <= 2:
        slug = "-".join(tokens).lower()
        exact = _lookup_ecosystems_pkg("pypi.org", slug, "pypi", "pip install")
        if exact:
            candidates.append(exact)

    gh_items, err = search_github(
        query,
        language="python",
        kind="library",
        limit=limit,
        include_archived=include_archived,
    )
    for item in gh_items:
        item.sources = ["github", "pypi"]
        candidates.append(item)
    return candidates[:limit], err if not candidates else None


def _mcp_entry_to_candidate(entry: dict[str, Any]) -> Candidate | None:
    srv = entry.get("server") if isinstance(entry.get("server"), dict) else entry
    name = str(srv.get("name") or "")
    if not name:
        return None
    repo_obj = srv.get("repository") or {}
    repo_url = str(repo_obj.get("url") or "") if isinstance(repo_obj, dict) else ""
    website = str(srv.get("websiteUrl") or "")
    remotes = srv.get("remotes") or []
    packages = srv.get("packages") or []
    install_cmd = ""
    if remotes and isinstance(remotes[0], dict) and remotes[0].get("url"):
        install_cmd = f"MCP URL: {remotes[0]['url']}"
    elif packages and isinstance(packages[0], dict):
        pkg = packages[0]
        reg_type = str(pkg.get("registryType") or pkg.get("registry_type") or "")
        ident = str(pkg.get("identifier") or pkg.get("name") or "")
        if reg_type == "npm" and ident:
            install_cmd = f"npx -y {ident}"
        elif reg_type == "pypi" and ident:
            install_cmd = f"uvx {ident}"
        elif ident:
            install_cmd = f"{reg_type}: {ident}".strip(": ")
    meta = (entry.get("_meta") or {}).get("io.modelcontextprotocol.registry/official") or {}
    updated = str(meta.get("updatedAt") or meta.get("publishedAt") or "")
    status = str(meta.get("status") or "").lower()
    return Candidate(
        name=name,
        ecosystem="mcp",
        url=website or repo_url or f"https://registry.modelcontextprotocol.io/v0/servers?search={urllib.parse.quote(name)}",
        repo_url=repo_url,
        homepage=website,
        install_cmd=install_cmd,
        description=str(srv.get("description") or "").strip(),
        version=str(srv.get("version") or ""),
        updated_at=updated,
        deprecated=status in ("deprecated", "deleted"),
        topics=["mcp-server"],
        sources=["mcp"],
        kind="mcp",
    )


def search_mcp_registry(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search the Official Model Context Protocol Registry."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://registry.modelcontextprotocol.io/v0/servers?search={q_encoded}&limit={min(limit * 2, 25)}"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "mcp_empty"
    seen: set[str] = set()
    out: list[Candidate] = []
    for entry in data.get("servers") or []:
        cand = _mcp_entry_to_candidate(entry)
        if not cand or cand.name in seen:
            continue
        seen.add(cand.name)
        out.append(cand)
        if len(out) >= limit:
            break
    return out, None


def search_github_plugins(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search GitHub for MCP servers, Antigravity/Claude/Gemini plugins, and agent skills."""
    q = query.strip()
    mcp_items, err1 = search_github(f"{q} topic:mcp-server", kind="plugin", limit=max(4, limit // 2 + 2))
    plugin_items, err2 = search_github(
        f"{q} mcp in:name,description",
        kind="plugin",
        limit=max(4, limit // 2 + 2),
    )
    combined = mcp_items + plugin_items
    err = err1 if not combined else (err2 if not combined else None)
    return combined[: limit * 2], err


def search_crates(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search crates.io for Rust libraries and CLI tools."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://crates.io/api/v1/crates?q={q_encoded}&per_page={min(limit, 20)}&sort=downloads"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "crates_empty"
    out: list[Candidate] = []
    for cr in (data.get("crates") or [])[:limit]:
        name = str(cr.get("name") or "")
        if not name:
            continue
        out.append(
            Candidate(
                name=name,
                ecosystem="crates",
                url=f"https://crates.io/crates/{name}",
                repo_url=str(cr.get("repository") or ""),
                homepage=str(cr.get("homepage") or ""),
                install_cmd=f"cargo add {name}",
                description=str(cr.get("description") or "").strip(),
                language="Rust",
                version=str(cr.get("default_version") or cr.get("max_version") or ""),
                monthly_downloads=_safe_int(cr.get("recent_downloads")) // 3,
                updated_at=str(cr.get("updated_at") or ""),
                deprecated=bool(cr.get("yanked")),
                sources=["crates"],
                kind="library",
            )
        )
    return out, None


def search_docker(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search Docker Hub for self-hosted open-source services/containers."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://hub.docker.com/v2/search/repositories/?query={q_encoded}&page_size={min(limit, 20)}"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "docker_empty"
    out: list[Candidate] = []
    for item in (data.get("results") or [])[:limit]:
        name = str(item.get("repo_name") or "")
        if not name:
            continue
        hub_url = f"https://hub.docker.com/_/{name}" if item.get("is_official") else f"https://hub.docker.com/r/{name}"
        out.append(
            Candidate(
                name=name,
                ecosystem="docker",
                url=hub_url,
                install_cmd=f"docker pull {name}",
                description=str(item.get("short_description") or "").strip(),
                stars=_safe_int(item.get("star_count")),
                monthly_downloads=_safe_int(item.get("pull_count")) // 12,
                sources=["docker"],
                kind="service",
            )
        )
    return out, None


def search_packagist(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search Packagist for PHP packages."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://packagist.org/search.json?q={q_encoded}&per_page={min(limit, 20)}"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "packagist_empty"
    out: list[Candidate] = []
    for item in (data.get("results") or [])[:limit]:
        name = str(item.get("name") or "")
        if not name:
            continue
        out.append(
            Candidate(
                name=name,
                ecosystem="packagist",
                url=str(item.get("url") or f"https://packagist.org/packages/{name}"),
                repo_url=str(item.get("repository") or ""),
                install_cmd=f"composer require {name}",
                description=str(item.get("description") or "").strip(),
                language="PHP",
                stars=_safe_int(item.get("favers")),
                monthly_downloads=_safe_int(item.get("downloads")) // 12,
                sources=["packagist"],
                kind="library",
            )
        )
    return out, None


def inspect_github_repo(owner_repo: str) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch detailed GitHub repository metrics and latest release."""
    clean = owner_repo.strip().strip("/")
    data, err = fetch_gh_api(f"repos/{clean}")
    if err or not isinstance(data, dict):
        return None, err or "github_not_found"
    rel_data, _ = fetch_gh_api(f"repos/{clean}/releases/latest")
    latest_release = ""
    if isinstance(rel_data, dict):
        latest_release = str(rel_data.get("tag_name") or "")
    lic_obj = data.get("license") or {}
    return {
        "target": clean,
        "ecosystem": "github",
        "name": data.get("full_name") or clean,
        "description": str(data.get("description") or "").strip(),
        "url": data.get("html_url") or f"https://github.com/{clean}",
        "homepage": data.get("homepage") or "",
        "language": data.get("language") or "",
        "license": lic_obj.get("spdx_id") or lic_obj.get("name") or "unknown",
        "stars": _safe_int(data.get("stargazers_count")),
        "forks": _safe_int(data.get("forks_count")),
        "open_issues": _safe_int(data.get("open_issues_count")),
        "archived": bool(data.get("archived")),
        "pushed_at": data.get("pushed_at") or "",
        "created_at": data.get("created_at") or "",
        "latest_release": latest_release,
        "topics": data.get("topics") or [],
        "default_branch": data.get("default_branch") or "main",
    }, None


def inspect_package(ecosystem: str, package_name: str) -> tuple[dict[str, Any] | None, str | None]:
    """Inspect a package via ecosyste.ms (+ optional GitHub enrichment)."""
    reg_map = {
        "pypi": ("pypi.org", "pip install"),
        "npm": ("npmjs.org", "npm install"),
        "crates": ("crates.io", "cargo add"),
        "packagist": ("packagist.org", "composer require"),
        "go": ("proxy.golang.org", "go get"),
        "rubygems": ("rubygems.org", "gem install"),
    }
    if ecosystem not in reg_map:
        return None, f"unsupported_ecosystem:{ecosystem}"
    registry, install_prefix = reg_map[ecosystem]
    cand = _lookup_ecosystems_pkg(registry, package_name, ecosystem, install_prefix)
    if not cand:
        return None, f"package_not_found:{ecosystem}:{package_name}"
    info = cand.to_dict()
    repo_key = normalize_repo_url(cand.repo_url)
    if repo_key.startswith("github.com/"):
        gh_slug = repo_key.removeprefix("github.com/")
        gh_info, _ = inspect_github_repo(gh_slug)
        if gh_info:
            info["github"] = {
                "stars": gh_info["stars"],
                "forks": gh_info["forks"],
                "open_issues": gh_info["open_issues"],
                "pushed_at": gh_info["pushed_at"],
                "archived": gh_info["archived"],
                "latest_release": gh_info["latest_release"],
            }
            info["stars"] = gh_info["stars"]
            info["archived"] = gh_info["archived"]
    return info, None
