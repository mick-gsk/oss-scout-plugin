"""Registry search and inspection adapters (GitHub, npm, PyPI, MCP, Crates, Docker, Packagist, Maven, NuGet, RubyGems, Go)."""

from __future__ import annotations

import concurrent.futures
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any

from http_client import fetch_gh_api, fetch_json
from models import Candidate, format_bytes, normalize_repo_url

_OSV_ECOSYSTEM_MAP = {
    "npm": "npm",
    "pypi": "PyPI",
    "crates": "crates.io",
    "packagist": "Packagist",
    "go": "Go",
    "rubygems": "RubyGems",
    "maven": "Maven",
    "nuget": "NuGet",
}

_SCORECARD_KEY_CHECKS = (
    "Maintained",
    "Vulnerabilities",
    "Branch-Protection",
    "Code-Review",
    "Security-Policy",
    "Dangerous-Workflow",
    "License",
)

_SEVERITY_RANK = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}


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
    slug = urllib.parse.quote(pkg_name.strip(), safe="")
    if ecosystem in ("pypi", "npm", "crates", "packagist", "rubygems"):
        slug = urllib.parse.quote(pkg_name.strip().lower(), safe="")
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
    install_cmd = f"{install_prefix} {name}".strip() if install_prefix else name
    lang_map = {
        "pypi": "Python",
        "npm": "TypeScript/JavaScript",
        "crates": "Rust",
        "packagist": "PHP",
        "go": "Go",
        "rubygems": "Ruby",
        "maven": "Java/Kotlin",
        "nuget": "C#/.NET",
    }
    return Candidate(
        name=name,
        ecosystem=ecosystem,
        url=str(data.get("registry_url") or ""),
        repo_url=str(data.get("repository_url") or ""),
        homepage=str(data.get("homepage") or ""),
        install_cmd=install_cmd,
        description=str(data.get("description") or "").strip(),
        language=lang_map.get(ecosystem, ""),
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


def search_go(query: str, *, limit: int = 8, include_archived: bool = False) -> tuple[list[Candidate], str | None]:
    """Search Go modules via optional exact ecosyste.ms lookup + GitHub Go search."""
    candidates: list[Candidate] = []
    q = query.strip()
    if "/" in q and " " not in q and "." in q.split("/", 1)[0]:
        exact = _lookup_ecosystems_pkg("proxy.golang.org", q, "go", "go get")
        if exact:
            candidates.append(exact)

    gh_items, err = search_github(
        q,
        language="go",
        kind="library",
        limit=limit,
        include_archived=include_archived,
    )
    for item in gh_items:
        item.sources = ["github", "go"]
        if not item.install_cmd and item.name and "/" in item.name:
            item.install_cmd = f"go get github.com/{item.name}"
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


def search_maven(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search Maven Central for Java/Kotlin artifacts (free, tokenless Solr search API)."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://search.maven.org/solrsearch/select?q={q_encoded}&rows={min(limit, 20)}&wt=json"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "maven_empty"
    docs = ((data.get("response") or {}).get("docs")) or []
    out: list[Candidate] = []
    for doc in docs[:limit]:
        gid = str(doc.get("g") or "")
        aid = str(doc.get("a") or "")
        if not gid or not aid:
            continue
        coord = f"{gid}:{aid}"
        ver = str(doc.get("latestVersion") or "")
        ts_ms = _safe_int(doc.get("timestamp"))
        updated_at = (
            datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if ts_ms > 0
            else ""
        )
        out.append(
            Candidate(
                name=coord,
                ecosystem="maven",
                url=f"https://central.sonatype.com/artifact/{gid}/{aid}",
                install_cmd=f"{coord}:{ver}" if ver else coord,
                description=f"Maven artifact {coord} ({_safe_int(doc.get('versionCount'))} versions)",
                language="Java/Kotlin",
                version=ver,
                updated_at=updated_at,
                sources=["maven"],
                kind="library",
            )
        )
    return out, None


def search_nuget(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search NuGet.org for .NET / C# packages."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://azuresearch-usnc.nuget.org/query?q={q_encoded}&take={min(limit, 20)}&prerelease=false"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], err or "nuget_empty"
    out: list[Candidate] = []
    for item in (data.get("data") or [])[:limit]:
        pkg_id = str(item.get("id") or "")
        if not pkg_id:
            continue
        proj_url = str(item.get("projectUrl") or "")
        tags = item.get("tags") or []
        out.append(
            Candidate(
                name=pkg_id,
                ecosystem="nuget",
                url=f"https://www.nuget.org/packages/{pkg_id}",
                repo_url=proj_url if "github.com" in proj_url.lower() else "",
                homepage=proj_url,
                install_cmd=f"dotnet add package {pkg_id}",
                description=str(item.get("description") or item.get("summary") or "").strip(),
                language="C#/.NET",
                version=str(item.get("version") or ""),
                monthly_downloads=_safe_int(item.get("totalDownloads")) // 24,
                topics=[str(t) for t in tags[:8]] if isinstance(tags, list) else [],
                sources=["nuget"],
                kind="library",
            )
        )
    return out, None


def search_rubygems(query: str, *, limit: int = 8) -> tuple[list[Candidate], str | None]:
    """Search RubyGems.org for Ruby gems."""
    q_encoded = urllib.parse.quote(query.strip())
    url = f"https://rubygems.org/api/v1/search.json?query={q_encoded}"
    data, err = fetch_json(url)
    if err or not isinstance(data, list):
        return [], err or "rubygems_empty"
    out: list[Candidate] = []
    for item in data[:limit]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        if not name:
            continue
        lics = item.get("licenses") or []
        lic = str(lics[0]) if isinstance(lics, list) and lics else ""
        repo = str(item.get("source_code_uri") or "")
        home = str(item.get("homepage_uri") or "")
        out.append(
            Candidate(
                name=name,
                ecosystem="rubygems",
                url=str(item.get("project_uri") or f"https://rubygems.org/gems/{name}"),
                repo_url=repo or (home if "github.com" in home.lower() else ""),
                homepage=home,
                install_cmd=f"gem install {name}",
                description=str(item.get("info") or "").strip(),
                language="Ruby",
                license=lic,
                version=str(item.get("version") or ""),
                monthly_downloads=_safe_int(item.get("downloads")) // 24,
                sources=["rubygems"],
                kind="library",
            )
        )
    return out, None


def fetch_osv_vulnerabilities(
    ecosystem: str,
    package_name: str,
    version: str | None = None,
) -> dict[str, Any]:
    """Query OSV.dev for known CVEs / security advisories (free, tokenless POST API)."""
    osv_eco = _OSV_ECOSYSTEM_MAP.get(ecosystem.lower())
    if not osv_eco:
        return {"checked": False, "count": None, "ids": [], "error": f"unsupported_osv_ecosystem:{ecosystem}"}

    body: dict[str, Any] = {"package": {"name": package_name, "ecosystem": osv_eco}}
    if version:
        body["version"] = version

    data, err = fetch_json(
        "https://api.osv.dev/v1/query",
        method="POST",
        json_body=body,
        timeout=6.0,
    )
    if err or not isinstance(data, dict):
        return {"checked": False, "ecosystem": osv_eco, "version": version or None, "count": None, "ids": [], "error": err or "osv_error"}

    vulns = data.get("vulns") or []
    ids: list[str] = []
    max_sev = ""
    max_rank = 0
    for vuln in vulns:
        if not isinstance(vuln, dict):
            continue
        vid = str(vuln.get("id") or "")
        aliases = [str(a) for a in (vuln.get("aliases") or []) if str(a).startswith("CVE-")]
        label = aliases[0] if aliases else vid
        if label and label not in ids:
            ids.append(label)
        db_spec = vuln.get("database_specific") if isinstance(vuln.get("database_specific"), dict) else {}
        sev = str(db_spec.get("severity") or "").upper()
        rank = _SEVERITY_RANK.get(sev, 0)
        if rank > max_rank:
            max_rank = rank
            max_sev = sev

    return {
        "checked": True,
        "ecosystem": osv_eco,
        "version": version or None,
        "count": len(vulns),
        "max_severity": max_sev or ("NONE" if not vulns else "UNKNOWN"),
        "ids": ids[:10],
    }


def fetch_openssf_scorecard(owner_repo: str) -> dict[str, Any]:
    """Fetch OpenSSF Scorecard health score for a GitHub repository (graceful fallback if unavailable)."""
    clean = owner_repo.strip().strip("/")
    url = f"https://api.securityscorecards.dev/projects/github.com/{clean}"
    data, err = fetch_json(url, timeout=6.0)
    if err == "not_found":
        return {"available": False, "score": None}
    if err or not isinstance(data, dict):
        return {"available": False, "score": None, "error": err or "scorecard_unavailable"}

    raw_score = data.get("score")
    score_val: float | None = None
    try:
        if raw_score is not None:
            score_val = round(float(raw_score), 1)
    except (TypeError, ValueError):
        score_val = None

    checks_out: dict[str, int] = {}
    for chk in data.get("checks") or []:
        if not isinstance(chk, dict):
            continue
        cname = str(chk.get("name") or "")
        if cname in _SCORECARD_KEY_CHECKS:
            cscore = chk.get("score")
            if isinstance(cscore, (int, float)):
                checks_out[cname] = int(cscore)

    return {
        "available": score_val is not None,
        "score": score_val,
        "date": str(data.get("date") or ""),
        "checks": checks_out,
    }


def _exports_has_key(obj: Any, target_key: str) -> bool:
    if isinstance(obj, dict):
        if target_key in obj:
            return True
        return any(_exports_has_key(v, target_key) for v in obj.values())
    if isinstance(obj, list):
        return any(_exports_has_key(v, target_key) for v in obj)
    return False


def _exports_has_suffix(obj: Any, suffixes: tuple[str, ...]) -> bool:
    if isinstance(obj, str):
        return obj.endswith(suffixes)
    if isinstance(obj, dict):
        return any(_exports_has_suffix(v, suffixes) for v in obj.values())
    if isinstance(obj, list):
        return any(_exports_has_suffix(v, suffixes) for v in obj)
    return False


def _detect_npm_module_format(pkg: dict[str, Any]) -> str:
    pkg_type = str(pkg.get("type") or "").lower()
    exports = pkg.get("exports")
    has_esm = (
        pkg_type == "module"
        or bool(pkg.get("module"))
        or _exports_has_key(exports, "import")
        or _exports_has_suffix(exports, (".mjs",))
    )
    has_cjs = (
        _exports_has_key(exports, "require")
        or _exports_has_suffix(exports, (".cjs",))
        or (pkg_type != "module" and bool(pkg.get("main") or (isinstance(exports, str) and exports.endswith(".js"))))
    )
    if has_esm and has_cjs:
        return "dual"
    if has_esm:
        return "esm"
    return "cjs"


def _definitely_typed_name(package_name: str) -> str:
    if package_name.startswith("@") and "/" in package_name:
        scope, name = package_name[1:].split("/", 1)
        return f"@types/{scope}__{name}"
    return f"@types/{package_name}"


def fetch_npm_package_details(package_name: str) -> dict[str, Any] | None:
    """Fetch TypeScript types, ESM/CJS format, direct dependency count, and unpacked size from npm registry."""
    pkg = package_name.strip()
    data: Any | None = None

    if not pkg.startswith("@"):
        url = f"https://registry.npmjs.org/{urllib.parse.quote(pkg, safe='')}/latest"
        data, _ = fetch_json(url, timeout=6.0)

    if not isinstance(data, dict):
        # Scoped packages (or fallback): abbreviated install metadata is compact and works for @scope/pkg.
        url = f"https://registry.npmjs.org/{urllib.parse.quote(pkg, safe='')}"
        packument, err = fetch_json(
            url,
            headers={"Accept": "application/vnd.npm.install-v1+json"},
            timeout=6.0,
        )
        if err or not isinstance(packument, dict):
            return None
        latest_ver = str((packument.get("dist-tags") or {}).get("latest") or "")
        versions = packument.get("versions") or {}
        if latest_ver and isinstance(versions.get(latest_ver), dict):
            data = versions[latest_ver]
        else:
            return None

    exports = data.get("exports")
    has_bundled_types = bool(data.get("types") or data.get("typings") or _exports_has_key(exports, "types"))
    types_status = "bundled"
    if not has_bundled_types:
        if pkg.startswith("@types/"):
            types_status = "bundled"
        else:
            dt_pkg = _definitely_typed_name(pkg)
            dt_url = f"https://registry.npmjs.org/{urllib.parse.quote(dt_pkg, safe='')}"
            dt_data, dt_err = fetch_json(
                dt_url,
                headers={"Accept": "application/vnd.npm.install-v1+json"},
                timeout=4.0,
            )
            types_status = dt_pkg if (not dt_err and isinstance(dt_data, dict) and dt_data.get("name")) else "none"

    deps = data.get("dependencies") if isinstance(data.get("dependencies"), dict) else {}
    peer_deps = data.get("peerDependencies") if isinstance(data.get("peerDependencies"), dict) else {}
    dist = data.get("dist") if isinstance(data.get("dist"), dict) else {}
    unpacked_size = _safe_int(dist.get("unpackedSize")) or None
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    install_scripts = [s for s in ("preinstall", "install", "postinstall") if scripts.get(s)]
    script_text = " ".join(str(scripts.get(s) or "") for s in install_scripts).lower()
    dep_names = {str(k).lower() for k in deps}
    has_native_addon = (
        bool(data.get("gypfile"))
        or "node-gyp" in script_text
        or "prebuild-install" in script_text
        or bool(dep_names.intersection({"node-gyp", "node-pre-gyp", "@mapbox/node-pre-gyp", "prebuild-install", "node-addon-api"}))
    )
    engines = data.get("engines") if isinstance(data.get("engines"), dict) else {}

    return {
        "version": str(data.get("version") or ""),
        "typescript_types": types_status,
        "module_format": _detect_npm_module_format(data),
        "direct_dependencies": len(deps),
        "peer_dependencies": len(peer_deps),
        "unpacked_size_bytes": unpacked_size,
        "unpacked_size": format_bytes(unpacked_size),
        "has_install_scripts": bool(install_scripts),
        "has_native_addon": has_native_addon,
        "engines_node": str(engines.get("node") or ""),
    }


def inspect_github_repo(owner_repo: str, *, include_scorecard: bool = True) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch detailed GitHub repository metrics, latest release, and optional OpenSSF Scorecard."""
    clean = owner_repo.strip().strip("/")
    data, err = fetch_gh_api(f"repos/{clean}")
    if err or not isinstance(data, dict):
        return None, err or "github_not_found"

    latest_release = ""
    scorecard: dict[str, Any] = {"available": False, "score": None}

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        rel_fut = pool.submit(fetch_gh_api, f"repos/{clean}/releases/latest")
        sc_fut = pool.submit(fetch_openssf_scorecard, clean) if include_scorecard else None

        rel_data, _ = rel_fut.result()
        if isinstance(rel_data, dict):
            latest_release = str(rel_data.get("tag_name") or "")
        if sc_fut is not None:
            scorecard = sc_fut.result()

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
        "security": {"openssf_scorecard": scorecard},
    }, None


def inspect_package(ecosystem: str, package_name: str) -> tuple[dict[str, Any] | None, str | None]:
    """Inspect a package via ecosyste.ms + parallel OSV.dev, OpenSSF Scorecard, GitHub, and npm fit checks."""
    reg_map = {
        "pypi": ("pypi.org", "pip install"),
        "npm": ("npmjs.org", "npm install"),
        "crates": ("crates.io", "cargo add"),
        "packagist": ("packagist.org", "composer require"),
        "go": ("proxy.golang.org", "go get"),
        "rubygems": ("rubygems.org", "gem install"),
        "maven": ("repo1.maven.org", ""),
        "nuget": ("nuget.org", "dotnet add package"),
    }
    if ecosystem not in reg_map:
        return None, f"unsupported_ecosystem:{ecosystem}"
    registry, install_prefix = reg_map[ecosystem]
    cand = _lookup_ecosystems_pkg(registry, package_name, ecosystem, install_prefix)
    if not cand:
        return None, f"package_not_found:{ecosystem}:{package_name}"
    info = cand.to_dict()
    repo_key = normalize_repo_url(cand.repo_url)
    gh_slug = repo_key.removeprefix("github.com/") if repo_key.startswith("github.com/") else ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        osv_fut = pool.submit(fetch_osv_vulnerabilities, ecosystem, cand.name, cand.version or None)
        gh_fut = pool.submit(inspect_github_repo, gh_slug, include_scorecard=True) if gh_slug else None
        npm_fut = pool.submit(fetch_npm_package_details, cand.name) if ecosystem == "npm" else None

        osv_result = osv_fut.result()
        gh_info = gh_fut.result()[0] if gh_fut is not None else None
        npm_details = npm_fut.result() if npm_fut is not None else None

    scorecard: dict[str, Any] = {"available": False, "score": None}
    if gh_info:
        scorecard = (gh_info.get("security") or {}).get("openssf_scorecard") or scorecard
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

    info["security"] = {
        "osv": osv_result,
        "openssf_scorecard": scorecard,
    }
    if npm_details:
        info["npm"] = npm_details
    return info, None
