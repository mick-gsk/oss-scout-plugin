#!/usr/bin/env python3
"""CLI entrypoint for oss-scout: fast multi-registry open-source & plugin scout."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from engine import (
    ALL_ECOSYSTEMS,
    compare_targets,
    compose_solution,
    format_compare_markdown,
    format_compose_markdown,
    format_search_markdown,
    inspect_target,
    run_search,
    scan_workspace_deps,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="oss-scout",
        description="Search, inspect, compare, and compose open-source tools, libraries, plugins, and MCP servers.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search GitHub, npm, PyPI, MCP Registry, Crates, Docker, Packagist, Maven, NuGet, RubyGems, Go.")
    p_search.add_argument("query", help="Problem or capability query (e.g. 'pdf table extraction').")
    p_search.add_argument(
        "--ecosystems",
        default="",
        help=f"Comma-separated ecosystems ({','.join(ALL_ECOSYSTEMS)}).",
    )
    p_search.add_argument(
        "--kind",
        default="any",
        choices=("any", "library", "cli", "plugin", "mcp", "service"),
        help="Artifact kind to prioritize.",
    )
    p_search.add_argument("--language", default="", help="Optional language filter (e.g. python, typescript, rust, java, csharp, go, ruby).")
    p_search.add_argument("--limit", type=int, default=10, help="Max ranked results (default: 10).")
    p_search.add_argument("--min-stars", type=int, default=0, help="Minimum GitHub stars filter.")
    p_search.add_argument("--include-archived", action="store_true", help="Include archived/deprecated projects.")
    p_search.add_argument(
        "--license",
        default="any",
        choices=("any", "permissive", "no-copyleft"),
        help="License compatibility filter.",
    )
    p_search.add_argument("--workspace", default=".", help="Workspace directory for package manager & .oss-scout.json policy (default: current directory).")
    p_search.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_plugins = sub.add_parser("plugins", help="Search MCP servers, agent plugins, skills, and extensions.")
    p_plugins.add_argument("query", help="Capability or integration to search (e.g. 'postgres', 'playwright').")
    p_plugins.add_argument("--limit", type=int, default=10, help="Max ranked results.")
    p_plugins.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_inspect = sub.add_parser("inspect", help="Inspect health, security (OSV/OpenSSF), npm fit, license, and release info for a candidate.")
    p_inspect.add_argument("target", help="Target: owner/repo, GitHub URL, pypi:<pkg>, npm:<pkg>, crates:<pkg>, maven:<g:a>, nuget:<pkg>, mcp:<name>.")
    p_inspect.add_argument("--workspace", default=".", help="Workspace directory for package manager & .oss-scout.json policy.")
    p_inspect.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_compare = sub.add_parser("compare", help="Compare 2-4 candidates side-by-side (adoption, security, license, footprint, TS types).")
    p_compare.add_argument("targets", nargs="+", help="2-4 targets (e.g. npm:zod npm:valibot npm:yup).")
    p_compare.add_argument("--workspace", default=".", help="Workspace directory for package manager & .oss-scout.json policy.")
    p_compare.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_compose = sub.add_parser(
        "compose",
        help="Combine specific parts of existing plugins, libraries, CLIs, and local deps to solve a multi-part goal.",
    )
    p_compose.add_argument("goal", help="Overall goal or workflow (e.g. 'scrape web tables and validate schema and store in postgres').")
    p_compose.add_argument(
        "--step",
        action="append",
        default=[],
        help="Explicit sub-capability (repeatable; optional '<kind>:<query>' prefix, e.g. --step 'plugin:playwright mcp' --step 'library:schema validation').",
    )
    p_compose.add_argument(
        "--kind",
        default="any",
        choices=("any", "library", "cli", "plugin", "mcp", "service"),
        help="Default artifact kind for steps.",
    )
    p_compose.add_argument("--language", default="", help="Optional default language.")
    p_compose.add_argument("--license", default="any", choices=("any", "permissive", "no-copyleft"), help="License compatibility filter.")
    p_compose.add_argument("--min-stars", type=int, default=0, help="Minimum GitHub stars filter.")
    p_compose.add_argument("--per-step-limit", type=int, default=3, help="Max candidates per building block (default: 3).")
    p_compose.add_argument("--workspace", default=".", help="Workspace directory for local dep reuse, PM detection, and .oss-scout.json policy.")
    p_compose.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_deps = sub.add_parser("deps", help="Recursively scan workspace manifests for installed deps and version drift.")
    p_deps.add_argument("--workspace", default=".", help="Workspace directory path (default: current directory).")
    p_deps.add_argument("--query", default="", help="Optional package name or capability filter (e.g. 'validation', 'date', 'pdf').")
    p_deps.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_cfg = sub.add_parser(
        "config",
        help="Print ready-to-paste MCP server configuration for any AI coding agent or editor.",
    )
    p_cfg.add_argument(
        "--client",
        default="generic",
        choices=("generic", "cursor", "windsurf", "claude-desktop", "cline", "vscode", "codex", "zed", "opencode", "claude-code"),
        help="Target MCP client format (default: generic mcpServers JSON).",
    )
    p_cfg.add_argument(
        "--python",
        action="store_true",
        dest="use_python",
        help="Point directly to python3 + mcp_server.py instead of the Node.js cross-platform launcher.",
    )

    return parser


def _print_inspect_md(result: dict) -> str:
    if not result.get("ok") or not result.get("dossier"):
        return f"Inspect failed: {result.get('error', 'unknown error')}"
    d = result["dossier"]
    lines = [f"### OSS Inspect: `{d.get('name', d.get('target', ''))}`", ""]
    for key in (
        "ecosystem",
        "description",
        "url",
        "repo_url",
        "install_cmd",
        "version",
        "latest_release",
        "license",
        "license_tier",
        "stars",
        "monthly_downloads",
        "dependents",
        "forks",
        "open_issues",
        "age",
        "archived",
        "deprecated",
    ):
        val = d.get(key)
        if val not in (None, "", 0, False) or key in ("archived", "deprecated"):
            lines.append(f"- **{key}**: {val}")
    if d.get("github"):
        gh = d["github"]
        lines.append(
            f"- **github**: stars={gh.get('stars')}, forks={gh.get('forks')}, "
            f"open_issues={gh.get('open_issues')}, latest_release={gh.get('latest_release') or '-'}"
        )
    sec = d.get("security") or {}
    osv = sec.get("osv")
    if isinstance(osv, dict):
        if osv.get("checked"):
            ids_str = f" ({', '.join(osv.get('ids') or [])})" if osv.get("ids") else ""
            lines.append(
                f"- **osv_cves**: {osv.get('count', 0)} (max_severity={osv.get('max_severity', 'NONE')}){ids_str}"
            )
        elif osv.get("error"):
            lines.append(f"- **osv_cves**: unavailable ({osv['error']})")
    sc = sec.get("openssf_scorecard")
    if isinstance(sc, dict) and sc.get("available"):
        checks = sc.get("checks") or {}
        chk_str = ", ".join(f"{k}={v}" for k, v in checks.items())
        lines.append(
            f"- **openssf_scorecard**: {sc.get('score')}/10"
            + (f" ({sc.get('date')})" if sc.get("date") else "")
            + (f" [{chk_str}]" if chk_str else "")
        )
    npm_meta = d.get("npm")
    if isinstance(npm_meta, dict):
        lines.append(
            f"- **npm_fit**: types={npm_meta.get('typescript_types')}, format={npm_meta.get('module_format')}, "
            f"direct_deps={npm_meta.get('direct_dependencies')}, unpacked_size={npm_meta.get('unpacked_size')}, "
            f"native_addon={npm_meta.get('has_native_addon')}"
        )
    violations = d.get("policy_violations") or []
    if violations:
        lines.append(f"- **policy_violations**: ⚠️ {', '.join(violations)}")
    return "\n".join(lines)


def _print_deps_md(payload: dict) -> str:
    if payload.get("error"):
        return f"Workspace scan failed: {payload['error']}"
    deps = payload.get("dependencies") or []
    pms = payload.get("package_managers") or {}
    pm_note = f" | pkg managers: {', '.join(f'{k}={v}' for k, v in sorted(pms.items()))}" if pms else ""
    lines = [
        f"### Workspace dependencies ({len(deps)} matching across {payload.get('manifests_scanned', 0)} manifests in `{payload.get('workspace')}`{pm_note})"
    ]
    if payload.get("drift_count"):
        lines.append(f"⚠️ **Version drift detected in {payload['drift_count']} package(s).**")
    lines.append("")
    for dep in deps:
        sections = ",".join(dep.get("sections") or [])
        reason = f" _[via {dep['match_reason']}]_" if dep.get("match_reason") else ""
        if dep.get("has_drift"):
            vers = ", ".join(f"`{v}`" for v in dep.get("versions") or [])
            lines.append(
                f"- `{dep['ecosystem']}` **{dep['name']}** ⚠️ DRIFT ({vers}) "
                f"in {dep.get('occurrence_count', 1)} manifests [{sections}]{reason}"
            )
            for occ in dep.get("occurrences") or []:
                lines.append(f"  - `{occ['spec']}` in `{occ['source']}` ({occ['section']})")
        else:
            occ_count = dep.get("occurrence_count", 1)
            loc = f"{dep['source']}" if occ_count == 1 else f"{occ_count} manifests (e.g. {dep['source']})"
            lines.append(
                f"- `{dep['ecosystem']}` **{dep['name']}** `{dep['spec']}` ({loc}) [{sections}]{reason}"
            )
    return "\n".join(lines)


def format_client_config(client: str, *, use_python: bool = False) -> str:
    """Render ready-to-paste MCP configuration for popular AI coding agents and editors."""
    repo_root = _SCRIPT_DIR.parent
    if use_python:
        cmd = "python3"
        args = [str(_SCRIPT_DIR / "mcp_server.py")]
    else:
        cmd = "node"
        args = [str(_SCRIPT_DIR / "launch_mcp.mjs")]

    if client == "vscode":
        return json.dumps(
            {"servers": {"oss-scout": {"type": "stdio", "command": cmd, "args": args}}},
            indent=2,
        )
    if client == "zed":
        return json.dumps(
            {"context_servers": {"oss-scout": {"command": cmd, "args": args}}},
            indent=2,
        )
    if client == "opencode":
        return json.dumps(
            {"mcp": {"oss-scout": {"type": "local", "command": [cmd, *args], "enabled": True}}},
            indent=2,
        )
    if client == "codex":
        toml_args = ", ".join(json.dumps(a) for a in args)
        return f'[mcp_servers.oss-scout]\ncommand = {json.dumps(cmd)}\nargs = [{toml_args}]'
    if client == "claude-code":
        return (
            f"# Option A: Load full plugin (MCP server + skill)\n"
            f"claude --plugin-dir {repo_root}\n\n"
            f"# Option B: Register MCP server only\n"
            f"claude mcp add --transport stdio oss-scout -- {cmd} {' '.join(args)}"
        )
    return json.dumps({"mcpServers": {"oss-scout": {"command": cmd, "args": args}}}, indent=2)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "search":
        ecos = [e.strip() for e in args.ecosystems.split(",") if e.strip()] or None
        payload = run_search(
            args.query,
            ecosystems=ecos,
            kind=args.kind,
            language=args.language or None,
            limit=args.limit,
            min_stars=args.min_stars,
            include_archived=args.include_archived,
            license_filter=args.license,
            workspace=args.workspace or None,
        )
        print(json.dumps(payload, indent=2) if args.as_json else format_search_markdown(payload))
        return 0

    if args.command == "plugins":
        payload = run_search(args.query, kind="plugin", limit=args.limit)
        print(json.dumps(payload, indent=2) if args.as_json else format_search_markdown(payload))
        return 0

    if args.command == "inspect":
        payload = inspect_target(args.target, workspace=args.workspace or None)
        print(json.dumps(payload, indent=2) if args.as_json else _print_inspect_md(payload))
        return 0 if payload.get("ok") else 1

    if args.command == "compare":
        payload = compare_targets(args.targets, workspace=args.workspace or None)
        print(json.dumps(payload, indent=2) if args.as_json else format_compare_markdown(payload))
        return 0 if payload.get("ok") else 1

    if args.command == "compose":
        parsed_steps: list[str | dict] | None = None
        if args.step:
            parsed_steps = []
            for raw_step in args.step:
                s = raw_step.strip()
                if ":" in s:
                    prefix, rest = s.split(":", 1)
                    if prefix.strip().lower() in ("any", "library", "cli", "plugin", "mcp", "service") and rest.strip():
                        parsed_steps.append({"capability": rest.strip(), "query": rest.strip(), "kind": prefix.strip().lower()})
                        continue
                parsed_steps.append(s)
        payload = compose_solution(
            args.goal,
            steps=parsed_steps,
            kind=args.kind,
            language=args.language or None,
            license_filter=args.license,
            min_stars=args.min_stars,
            per_step_limit=args.per_step_limit,
            workspace=args.workspace or None,
        )
        print(json.dumps(payload, indent=2) if args.as_json else format_compose_markdown(payload))
        return 0 if payload.get("ok") else 1

    if args.command == "deps":
        payload = scan_workspace_deps(args.workspace, query=args.query)
        print(json.dumps(payload, indent=2) if args.as_json else _print_deps_md(payload))
        return 0 if not payload.get("error") else 1

    if args.command == "config":
        print(format_client_config(args.client, use_python=args.use_python))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
