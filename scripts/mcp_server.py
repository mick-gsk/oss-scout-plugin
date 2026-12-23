#!/usr/bin/env python3
"""Zero-dependency stdio MCP server (JSON-RPC 2.0) for oss-scout."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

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

SERVER_INFO = {"name": "oss-scout", "version": "0.2.0"}
DEFAULT_PROTOCOL = "2025-03-26"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "oss_search",
        "description": (
            "Search open-source libraries, CLI tools, services, and plugins in parallel across "
            "GitHub, npm, PyPI, Official MCP Registry, Crates.io, Docker Hub, Packagist, Maven Central, "
            "NuGet, RubyGems, and Go. Returns deduplicated candidates ranked by adoption, freshness, "
            "word-boundary relevance, and license fit (respecting optional repo `.oss-scout.json` policy "
            "and workspace package manager when `workspace` is provided)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Problem or capability to search for."},
                "ecosystems": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(ALL_ECOSYSTEMS)},
                    "description": "Optional subset of registries. Auto-selected by kind/language if omitted.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["any", "library", "cli", "plugin", "mcp", "service"],
                    "default": "any",
                    "description": "Artifact category to prioritize.",
                },
                "language": {"type": "string", "description": "Optional programming language filter (e.g. python, typescript, java, csharp, go, ruby)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                "min_stars": {"type": "integer", "minimum": 0, "default": 0},
                "license_filter": {
                    "type": "string",
                    "enum": ["any", "permissive", "no-copyleft"],
                    "default": "any",
                },
                "include_archived": {"type": "boolean", "default": False},
                "workspace": {
                    "type": "string",
                    "description": "Optional workspace path to detect lockfile package manager and apply `.oss-scout.json` policy.",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "default": "markdown",
                    "description": "Output format ('markdown' table or structured 'json').",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "oss_find_plugins",
        "description": (
            "Search for ready-made MCP servers, AI coding agent plugins, agent skills, "
            "and editor/framework extensions across the Official MCP Registry, GitHub, and npm."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Capability, integration, or service name."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                "format": {"type": "string", "enum": ["markdown", "json"], "default": "markdown"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "oss_inspect",
        "description": (
            "Fetch a deep health, adoption, release, security (OSV.dev CVEs, OpenSSF Scorecard), "
            "npm fit (TypeScript types, ESM/CJS, direct deps, unpacked size), and license dossier for one candidate. "
            "Accepts 'owner/repo', a GitHub URL, 'pypi:<pkg>', 'npm:<pkg>', 'crates:<pkg>', 'maven:<g:a>', 'nuget:<pkg>', or 'mcp:<name>'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Candidate identifier (e.g. 'owner/repo', 'pypi:pydantic', 'npm:zod')."},
                "workspace": {"type": "string", "description": "Optional workspace path for package manager and `.oss-scout.json` policy checks."},
            },
            "required": ["target"],
        },
    },
    {
        "name": "oss_compare",
        "description": (
            "Inspect 2-4 open-source candidates in parallel and return a side-by-side decision matrix "
            "covering adoption, freshness, license, OSV.dev CVEs, OpenSSF Scorecard, npm size/deps/TS types, "
            "and policy verdict."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "targets": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": 6,
                    "description": "2-4 candidate identifiers (e.g. ['npm:zod', 'npm:valibot', 'npm:yup']).",
                },
                "workspace": {"type": "string", "description": "Optional workspace path for package manager and `.oss-scout.json` policy checks."},
                "format": {"type": "string", "enum": ["markdown", "json"], "default": "markdown"},
            },
            "required": ["targets"],
        },
    },
    {
        "name": "oss_compose",
        "description": (
            "Decompose a multi-part problem into 2-5 building blocks and propose effective combinations of "
            "specific parts from existing plugins, MCP servers, libraries, CLIs, and already-installed workspace "
            "dependencies — including multi-part overlap detection, license/runtime boundary checks, and wiring notes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Overall problem or workflow to solve."},
                "steps": {
                    "type": "array",
                    "items": {
                        "oneOf": [
                            {"type": "string"},
                            {
                                "type": "object",
                                "properties": {
                                    "capability": {"type": "string", "description": "Role/part name (e.g. 'PDF table extraction')."},
                                    "query": {"type": "string", "description": "Search query for this part."},
                                    "kind": {"type": "string", "enum": ["any", "library", "cli", "plugin", "mcp", "service"]},
                                    "language": {"type": "string"},
                                    "ecosystems": {"type": "array", "items": {"type": "string", "enum": list(ALL_ECOSYSTEMS)}},
                                },
                            },
                        ]
                    },
                    "description": "Optional explicit sub-capabilities to combine (auto-decomposed from `goal` if omitted).",
                },
                "kind": {
                    "type": "string",
                    "enum": ["any", "library", "cli", "plugin", "mcp", "service"],
                    "default": "any",
                    "description": "Default artifact category for steps that do not specify one.",
                },
                "language": {"type": "string", "description": "Optional default programming language."},
                "license_filter": {"type": "string", "enum": ["any", "permissive", "no-copyleft"], "default": "any"},
                "min_stars": {"type": "integer", "minimum": 0, "default": 0},
                "per_step_limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "workspace": {
                    "type": "string",
                    "description": "Optional workspace path to reuse already-installed deps, detect lockfile PM, and apply `.oss-scout.json` policy.",
                },
                "format": {"type": "string", "enum": ["markdown", "json"], "default": "markdown"},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "oss_check_deps",
        "description": (
            "Recursively scan monorepo and single-repo manifests (package.json, pyproject.toml, requirements.txt, "
            "Cargo.toml, go.mod, composer.json, pom.xml, build.gradle, *.csproj) with pruning and workspace awareness. "
            "Reports all occurrences, dependency sections, version drift, detected package managers, and matches "
            "by package name, capability synonyms (e.g. 'validation', 'date', 'http', 'pdf', 'queue', 'auth'), "
            "or local node_modules descriptions."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string", "description": "Absolute or relative workspace directory path."},
                "query": {"type": "string", "description": "Optional package name or capability keyword filter (e.g. 'validation', 'date', 'pdf')."},
            },
            "required": ["workspace"],
        },
    },
]


def _execute_tool(name: str, args: dict[str, Any]) -> tuple[str, bool]:
    if name == "oss_search":
        payload = run_search(
            str(args.get("query") or ""),
            ecosystems=args.get("ecosystems"),
            kind=str(args.get("kind") or "any"),
            language=args.get("language") or None,
            limit=int(args.get("limit") or 8),
            min_stars=int(args.get("min_stars") or 0),
            include_archived=bool(args.get("include_archived", False)),
            license_filter=str(args.get("license_filter") or "any"),
            workspace=args.get("workspace") or None,
        )
        fmt = str(args.get("format") or "markdown").lower()
        return (json.dumps(payload, indent=2) if fmt == "json" else format_search_markdown(payload)), False

    if name == "oss_find_plugins":
        payload = run_search(
            str(args.get("query") or ""),
            kind="plugin",
            limit=int(args.get("limit") or 8),
        )
        fmt = str(args.get("format") or "markdown").lower()
        return (json.dumps(payload, indent=2) if fmt == "json" else format_search_markdown(payload)), False

    if name == "oss_inspect":
        payload = inspect_target(
            str(args.get("target") or ""),
            workspace=args.get("workspace") or None,
        )
        return json.dumps(payload, indent=2), not bool(payload.get("ok"))

    if name == "oss_compare":
        raw_targets = args.get("targets") or []
        targets = [str(t) for t in raw_targets] if isinstance(raw_targets, list) else []
        payload = compare_targets(targets, workspace=args.get("workspace") or None)
        fmt = str(args.get("format") or "markdown").lower()
        text = json.dumps(payload, indent=2) if fmt == "json" else format_compare_markdown(payload)
        return text, not bool(payload.get("ok"))

    if name == "oss_compose":
        payload = compose_solution(
            str(args.get("goal") or ""),
            steps=args.get("steps") if isinstance(args.get("steps"), list) else None,
            kind=str(args.get("kind") or "any"),
            language=args.get("language") or None,
            license_filter=str(args.get("license_filter") or "any"),
            min_stars=int(args.get("min_stars") or 0),
            per_step_limit=int(args.get("per_step_limit") or 3),
            workspace=args.get("workspace") or None,
        )
        fmt = str(args.get("format") or "markdown").lower()
        text = json.dumps(payload, indent=2) if fmt == "json" else format_compose_markdown(payload)
        return text, not bool(payload.get("ok"))

    if name == "oss_check_deps":
        payload = scan_workspace_deps(str(args.get("workspace") or "."), query=str(args.get("query") or ""))
        return json.dumps(payload, indent=2), bool(payload.get("error"))

    return f"Unknown tool: {name}", True


def handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request and return a response object (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        client_proto = params.get("protocolVersion") or DEFAULT_PROTOCOL
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments") or {}
        try:
            text, is_error = _execute_tool(tool_name, tool_args)
        except Exception as exc:
            text, is_error = f"Tool execution error: {exc}", True
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": text}], "isError": is_error},
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    """Run the newline-delimited JSON-RPC stdio loop."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
