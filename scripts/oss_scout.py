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

from engine import ALL_ECOSYSTEMS, format_search_markdown, inspect_target, run_search, scan_workspace_deps


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="oss-scout",
        description="Search open-source tools, libraries, plugins, and MCP servers across registries.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search GitHub, npm, PyPI, MCP Registry, Crates, Docker, Packagist.")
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
    p_search.add_argument("--language", default="", help="Optional language filter (e.g. python, typescript, rust).")
    p_search.add_argument("--limit", type=int, default=10, help="Max ranked results (default: 10).")
    p_search.add_argument("--min-stars", type=int, default=0, help="Minimum GitHub stars filter.")
    p_search.add_argument("--include-archived", action="store_true", help="Include archived/deprecated projects.")
    p_search.add_argument(
        "--license",
        default="any",
        choices=("any", "permissive", "no-copyleft"),
        help="License compatibility filter.",
    )
    p_search.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_plugins = sub.add_parser("plugins", help="Search MCP servers, agent plugins, skills, and extensions.")
    p_plugins.add_argument("query", help="Capability or integration to search (e.g. 'postgres', 'playwright').")
    p_plugins.add_argument("--limit", type=int, default=10, help="Max ranked results.")
    p_plugins.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_inspect = sub.add_parser("inspect", help="Inspect health, downloads, license, and release info for a candidate.")
    p_inspect.add_argument("target", help="Target: owner/repo, GitHub URL, pypi:<pkg>, npm:<pkg>, crates:<pkg>, mcp:<name>.")
    p_inspect.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

    p_deps = sub.add_parser("deps", help="Check dependencies already installed in a local workspace.")
    p_deps.add_argument("--workspace", default=".", help="Workspace directory path (default: current directory).")
    p_deps.add_argument("--query", default="", help="Optional keyword filter.")
    p_deps.add_argument("--json", action="store_true", dest="as_json", help="Output structured JSON.")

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
    return "\n".join(lines)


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
        )
        print(json.dumps(payload, indent=2) if args.as_json else format_search_markdown(payload))
        return 0

    if args.command == "plugins":
        payload = run_search(args.query, kind="plugin", limit=args.limit)
        print(json.dumps(payload, indent=2) if args.as_json else format_search_markdown(payload))
        return 0

    if args.command == "inspect":
        payload = inspect_target(args.target)
        print(json.dumps(payload, indent=2) if args.as_json else _print_inspect_md(payload))
        return 0 if payload.get("ok") else 1

    if args.command == "deps":
        payload = scan_workspace_deps(args.workspace, query=args.query)
        if args.as_json:
            print(json.dumps(payload, indent=2))
        else:
            deps = payload.get("dependencies") or []
            print(f"### Workspace dependencies ({len(deps)} matching in `{payload.get('workspace')}`)")
            for dep in deps:
                print(f"- `{dep['ecosystem']}` **{dep['name']}** `{dep['spec']}` ({dep['source']})")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
