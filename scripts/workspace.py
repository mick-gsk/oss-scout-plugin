"""Workspace intelligence: recursive monorepo dep scanning, drift detection, package manager & policy loading."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from models import classify_license

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]

PRUNE_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "env",
        ".tox",
        "dist",
        "build",
        "out",
        ".next",
        ".nuxt",
        ".svelte-kit",
        ".turbo",
        ".cache",
        ".parcel-cache",
        ".vite",
        "target",
        "coverage",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "vendor",
        "bin",
        "obj",
        ".pnpm-store",
        ".yarn",
        ".gradle",
        ".idea",
        ".vscode",
    }
)

EXACT_MANIFEST_NAMES = frozenset(
    {
        "package.json",
        "pyproject.toml",
        "requirements.txt",
        "Cargo.toml",
        "go.mod",
        "composer.json",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
    }
)

MAX_MANIFESTS = 500

# Maps capability / domain keywords -> known package names (lowercase) across ecosystems.
CAPABILITY_SYNONYMS: dict[str, tuple[str, ...]] = {
    "validation": (
        "zod",
        "valibot",
        "yup",
        "joi",
        "ajv",
        "arktype",
        "superstruct",
        "@sinclair/typebox",
        "typebox",
        "io-ts",
        "class-validator",
        "pydantic",
        "marshmallow",
        "cerberus",
        "voluptuous",
        "pandera",
        "validator",
        "fluentvalidation",
        "hibernate-validator",
    ),
    "schema": (
        "zod",
        "valibot",
        "yup",
        "joi",
        "ajv",
        "arktype",
        "@sinclair/typebox",
        "pydantic",
        "marshmallow",
        "jsonschema",
    ),
    "date": (
        "dayjs",
        "date-fns",
        "luxon",
        "moment",
        "temporal-polyfill",
        "chrono",
        "pendulum",
        "arrow",
        "python-dateutil",
        "pytz",
        "tzdata",
        "nesbot/carbon",
        "nodatime",
        "joda-time",
    ),
    "time": (
        "dayjs",
        "date-fns",
        "luxon",
        "moment",
        "chrono",
        "pendulum",
        "arrow",
        "python-dateutil",
        "nesbot/carbon",
        "nodatime",
    ),
    "datetime": ("dayjs", "date-fns", "luxon", "moment", "chrono", "pendulum", "arrow", "python-dateutil"),
    "http": (
        "axios",
        "ky",
        "got",
        "undici",
        "ofetch",
        "superagent",
        "node-fetch",
        "cross-fetch",
        "httpx",
        "requests",
        "aiohttp",
        "urllib3",
        "reqwest",
        "guzzlehttp/guzzle",
        "okhttp",
        "restsharp",
        "refit",
    ),
    "fetch": ("axios", "ky", "got", "undici", "ofetch", "node-fetch", "httpx", "requests", "aiohttp"),
    "pdf": (
        "pdf-lib",
        "pdfkit",
        "pdfjs-dist",
        "jspdf",
        "@react-pdf/renderer",
        "puppeteer",
        "playwright",
        "pypdf",
        "pypdf2",
        "pdfplumber",
        "pymupdf",
        "reportlab",
        "weasyprint",
        "pdfminer.six",
        "pdfbox",
        "questpdf",
    ),
    "queue": (
        "bullmq",
        "bull",
        "agenda",
        "bee-queue",
        "pg-boss",
        "graphile-worker",
        "celery",
        "rq",
        "dramatiq",
        "arq",
        "huey",
        "taskiq",
        "hangfire",
        "masstransit",
        "quartz",
    ),
    "job": ("bullmq", "bull", "pg-boss", "graphile-worker", "celery", "rq", "dramatiq", "arq", "hangfire", "quartz"),
    "auth": (
        "next-auth",
        "@auth/core",
        "better-auth",
        "lucia",
        "passport",
        "jose",
        "jsonwebtoken",
        "openid-client",
        "@azure/msal-node",
        "@azure/msal-browser",
        "authlib",
        "pyjwt",
        "python-jose",
        "passlib",
        "bcrypt",
        "bcryptjs",
        "argon2",
    ),
    "oauth": ("next-auth", "@auth/core", "better-auth", "passport", "openid-client", "authlib", "oauthlib"),
    "jwt": ("jose", "jsonwebtoken", "pyjwt", "python-jose", "authlib"),
    "logging": ("pino", "winston", "bunyan", "consola", "roarr", "structlog", "loguru", "tracing", "monolog/monolog", "serilog"),
    "logger": ("pino", "winston", "bunyan", "consola", "structlog", "loguru", "tracing", "monolog/monolog", "serilog"),
    "orm": (
        "prisma",
        "@prisma/client",
        "drizzle-orm",
        "typeorm",
        "knex",
        "kysely",
        "sequelize",
        "mikro-orm",
        "mongoose",
        "sqlalchemy",
        "sqlmodel",
        "tortoise-orm",
        "peewee",
        "diesel",
        "sqlx",
        "doctrine/orm",
        "microsoft.entityframeworkcore",
        "dapper",
    ),
    "database": ("prisma", "@prisma/client", "drizzle-orm", "pg", "mysql2", "better-sqlite3", "sqlalchemy", "psycopg", "asyncpg", "sqlx"),
    "testing": ("vitest", "jest", "mocha", "ava", "playwright", "cypress", "@testing-library/react", "msw", "pytest", "hypothesis", "xunit", "nunit"),
    "cli": ("commander", "yargs", "cac", "citty", "oclif", "@clack/prompts", "inquirer", "chalk", "picocolors", "click", "typer", "rich", "clap"),
    "csv": ("papaparse", "csv-parse", "csv-stringify", "fast-csv", "pandas", "polars", "csvhelper"),
    "excel": ("exceljs", "xlsx", "openpyxl", "xlsxwriter", "pandas", "closedxml", "epplus"),
    "xlsx": ("exceljs", "xlsx", "openpyxl", "xlsxwriter", "closedxml", "epplus"),
    "markdown": ("marked", "markdown-it", "remark", "unified", "rehype", "@mdx-js/mdx", "markdown", "mistune", "markdown-it-py", "markdig"),
    "cache": ("ioredis", "redis", "lru-cache", "keyv", "cache-manager", "cachetools", "diskcache"),
    "crypto": ("bcryptjs", "bcrypt", "argon2", "tweetnacl", "@noble/hashes", "@noble/ciphers", "cryptography", "pynacl"),
    "cron": ("node-cron", "cron", "croner", "bree", "apscheduler", "schedule"),
    "email": ("nodemailer", "resend", "@sendgrid/mail", "postmark", "mjml", "react-email", "aiosmtplib", "mailkit"),
    "yaml": ("js-yaml", "yaml", "pyyaml", "ruamel.yaml"),
    "toml": ("smol-toml", "@iarna/toml", "tomli", "tomlkit"),
    "xml": ("fast-xml-parser", "xml2js", "lxml", "defusedxml"),
    "html": ("cheerio", "jsdom", "linkedom", "dompurify", "beautifulsoup4", "lxml", "selectolax"),
    "i18n": ("i18next", "react-i18next", "next-intl", "react-intl", "lingui", "babel"),
    "websocket": ("ws", "socket.io", "socket.io-client", "partysocket", "websockets", "python-socketio"),
    "ratelimit": ("express-rate-limit", "rate-limiter-flexible", "@upstash/ratelimit", "bottleneck", "slowapi", "aiolimiter"),
    "chart": ("recharts", "chart.js", "echarts", "d3", "plotly.js", "visx", "matplotlib", "plotly", "altair"),
    "state": ("zustand", "jotai", "@reduxjs/toolkit", "redux", "mobx", "pinia", "xstate", "valtio"),
    "form": ("react-hook-form", "formik", "@tanstack/react-form", "vee-validate"),
    "table": ("@tanstack/react-table", "ag-grid-community", "ag-grid-react"),
    "retry": ("p-retry", "async-retry", "tenacity", "backoff", "polly"),
    "diff": ("diff", "diff-match-patch", "deepdiff"),
}


def detect_package_managers(workspace: str | Path) -> dict[str, str]:
    """Detect workspace package managers from lockfiles (e.g., pnpm/yarn/bun/npm, uv/poetry/pip)."""
    root = Path(workspace).resolve()
    detected: dict[str, str] = {}
    if not root.exists():
        return detected

    # Node / JS / TS lockfile priority
    if (root / "pnpm-lock.yaml").is_file() or (root / "pnpm-workspace.yaml").is_file():
        detected["npm"] = "pnpm"
    elif (root / "bun.lock").is_file() or (root / "bun.lockb").is_file():
        detected["npm"] = "bun"
    elif (root / "yarn.lock").is_file():
        detected["npm"] = "yarn"
    elif (root / "package-lock.json").is_file():
        detected["npm"] = "npm"
    elif (root / "package.json").is_file():
        try:
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8", errors="replace"))
            pm = str(pkg.get("packageManager") or "").lower()
            if pm.startswith("pnpm"):
                detected["npm"] = "pnpm"
            elif pm.startswith("yarn"):
                detected["npm"] = "yarn"
            elif pm.startswith("bun"):
                detected["npm"] = "bun"
            elif pm.startswith("npm"):
                detected["npm"] = "npm"
        except (OSError, json.JSONDecodeError):
            pass

    # Python lockfile priority
    if (root / "uv.lock").is_file():
        detected["pypi"] = "uv"
    elif (root / "poetry.lock").is_file():
        detected["pypi"] = "poetry"
    elif (root / "Pipfile.lock").is_file():
        detected["pypi"] = "pipenv"
    elif (root / "pyproject.toml").is_file() or (root / "requirements.txt").is_file():
        detected["pypi"] = "pip"

    return detected


def adapt_install_cmd(install_cmd: str, ecosystem: str, package_managers: dict[str, str] | None) -> str:
    """Rewrite generic install commands (e.g. `npm install foo`) to match the repo's package manager."""
    if not install_cmd or not package_managers:
        return install_cmd

    if ecosystem == "npm" and install_cmd.startswith("npm install "):
        pkg = install_cmd.removeprefix("npm install ").strip()
        pm = package_managers.get("npm")
        if pm == "pnpm":
            return f"pnpm add {pkg}"
        if pm == "yarn":
            return f"yarn add {pkg}"
        if pm == "bun":
            return f"bun add {pkg}"
        return install_cmd

    if ecosystem == "pypi" and install_cmd.startswith("pip install "):
        pkg = install_cmd.removeprefix("pip install ").strip()
        pm = package_managers.get("pypi")
        if pm == "uv":
            return f"uv add {pkg}"
        if pm == "poetry":
            return f"poetry add {pkg}"
        if pm == "pipenv":
            return f"pipenv install {pkg}"
        return install_cmd

    return install_cmd


def load_workspace_policy(workspace: str | Path | None) -> dict[str, Any]:
    """Load optional repo-local `.oss-scout.json` guardrails from workspace root."""
    if not workspace:
        return {}
    root = Path(workspace).resolve()
    cfg_path = root / ".oss-scout.json"
    if not cfg_path.is_file():
        return {}
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return {"_error": f"Failed to parse {cfg_path.name}"}
    if not isinstance(raw, dict):
        return {}

    policy: dict[str, Any] = {"_path": str(cfg_path)}
    if isinstance(raw.get("blocked_licenses"), list):
        policy["blocked_licenses"] = [str(x).strip() for x in raw["blocked_licenses"] if str(x).strip()]
    if isinstance(raw.get("preferred_ecosystems"), list):
        policy["preferred_ecosystems"] = [str(x).strip().lower() for x in raw["preferred_ecosystems"] if str(x).strip()]
    if isinstance(raw.get("min_stars"), int) and raw["min_stars"] > 0:
        policy["min_stars"] = raw["min_stars"]
    if isinstance(raw.get("runtime_constraints"), list):
        policy["runtime_constraints"] = [str(x).strip().lower() for x in raw["runtime_constraints"] if str(x).strip()]
    if isinstance(raw.get("blocked_packages"), list):
        policy["blocked_packages"] = [str(x).strip().lower() for x in raw["blocked_packages"] if str(x).strip()]
    return policy


def check_policy_violations(item: dict[str, Any], policy: dict[str, Any]) -> list[str]:
    """Return a list of policy violation descriptions for a candidate or inspect dossier."""
    if not policy:
        return []
    violations: list[str] = []

    name = str(item.get("name") or "").strip().lower()
    eco = str(item.get("ecosystem") or "").strip().lower()
    repo_url = str(item.get("repo_url") or item.get("url") or "").strip().lower()

    blocked_pkgs = policy.get("blocked_packages") or []
    for blocked in blocked_pkgs:
        b = blocked.lower()
        if b == name or b == f"{eco}:{name}" or (b and "/" in b and b in repo_url):
            violations.append(f"blocked_package:{blocked}")
            break

    lic = str(item.get("license") or "").strip()
    lic_upper = lic.upper()
    lic_tier = str(item.get("license_tier") or classify_license(lic)).lower()
    for blocked_lic in policy.get("blocked_licenses") or []:
        bl_l = blocked_lic.lower()
        bl_u = blocked_lic.upper()
        if bl_l in ("copyleft", "weak-copyleft", "unknown", "permissive") and lic_tier == bl_l:
            violations.append(f"blocked_license:{lic or 'unknown'} ({bl_l})")
            break
        if lic_upper and (lic_upper == bl_u or lic_upper.startswith(f"{bl_u}-") or bl_u in lic_upper):
            violations.append(f"blocked_license:{lic}")
            break

    constraints = set(policy.get("runtime_constraints") or [])
    if constraints:
        npm_meta = item.get("npm") if isinstance(item.get("npm"), dict) else {}
        desc_topics = " ".join(
            [
                str(item.get("description") or ""),
                " ".join(str(t) for t in (item.get("topics") or [])),
            ]
        ).lower()

        if "no-native-addons" in constraints:
            has_native = bool(npm_meta.get("has_native_addon")) or any(
                sig in desc_topics for sig in ("node-gyp", "native addon", "n-api", "napi", "c++ addon", "binding.gyp")
            )
            if has_native:
                violations.append("runtime_constraint:no-native-addons")

        if "browser-safe" in constraints:
            not_browser = bool(npm_meta.get("has_native_addon")) or bool(npm_meta.get("node_only")) or any(
                sig in desc_topics for sig in ("node-gyp", "native addon", "node.js only", "server-only")
            )
            if not_browser:
                violations.append("runtime_constraint:browser-safe")

    return violations


def _read_workspace_globs(root: Path) -> tuple[list[str], list[str]]:
    """Extract include and exclude workspace globs from pnpm-workspace.yaml and package.json#workspaces."""
    includes: list[str] = []
    excludes: list[str] = []

    pnpm_ws = root / "pnpm-workspace.yaml"
    if pnpm_ws.is_file():
        text = pnpm_ws.read_text(encoding="utf-8", errors="replace")
        in_packages = False
        for raw_line in text.splitlines():
            line = raw_line.split("#", 1)[0]
            stripped = line.strip()
            if not stripped:
                continue
            if re.match(r"^packages\s*:", stripped):
                in_packages = True
                continue
            if in_packages:
                if not line.startswith((" ", "\t", "-")):
                    in_packages = False
                    continue
                m = re.match(r"^\s*-\s*['\"]?([^'\"]+?)['\"]?\s*$", line)
                if m:
                    pat = m.group(1).strip().rstrip("/")
                    if pat.startswith("!"):
                        excludes.append(pat[1:].strip().rstrip("/"))
                    elif pat:
                        includes.append(pat)

    pkg_json = root / "package.json"
    if pkg_json.is_file():
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            data = {}
        ws = data.get("workspaces")
        ws_list: list[Any] = []
        if isinstance(ws, list):
            ws_list = ws
        elif isinstance(ws, dict) and isinstance(ws.get("packages"), list):
            ws_list = ws["packages"]
        for entry in ws_list:
            pat = str(entry).strip().rstrip("/")
            if pat.startswith("!"):
                excludes.append(pat[1:].strip().rstrip("/"))
            elif pat:
                includes.append(pat)

    # Deduplicate preserving order
    inc_dedup = list(dict.fromkeys(includes))
    exc_dedup = list(dict.fromkeys(excludes))
    return inc_dedup, exc_dedup


def _matches_any_glob(rel_posix: str, patterns: list[str]) -> bool:
    for pat in patterns:
        norm = pat.strip("/")
        if not norm:
            continue
        if fnmatch.fnmatch(rel_posix, norm) or fnmatch.fnmatch(rel_posix, f"{norm}/*"):
            return True
        if "**/" in norm and fnmatch.fnmatch(rel_posix, norm.replace("**/", "")):
            return True
    return False


def _find_manifests(root: Path, *, max_manifests: int = MAX_MANIFESTS) -> tuple[list[Path], list[str], bool]:
    """Recursively discover dependency manifests with directory pruning and workspace glob awareness."""
    include_globs, exclude_globs = _read_workspace_globs(root)
    found: list[Path] = []
    truncated = False

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        rel_dir = "" if current == root else current.relative_to(root).as_posix()

        # Prune heavy/generated directories and negated workspace patterns in place
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in PRUNE_DIRS:
                continue
            child_rel = f"{rel_dir}/{d}" if rel_dir else d
            if exclude_globs and _matches_any_glob(child_rel, exclude_globs):
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if fname in EXACT_MANIFEST_NAMES or fname.endswith(".csproj"):
                rel_file = f"{rel_dir}/{fname}" if rel_dir else fname
                if exclude_globs and _matches_any_glob(rel_file, exclude_globs):
                    continue
                found.append(current / fname)
                if len(found) >= max_manifests:
                    truncated = True
                    return found, include_globs, truncated

    return found, include_globs, truncated


def _parse_manifest(path: Path, root: Path) -> list[dict[str, str]]:
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    name = path.name
    if name == "package.json":
        return _parse_package_json(text, rel)
    if name == "requirements.txt":
        return _parse_requirements(text, rel)
    if name == "pyproject.toml":
        return _parse_pyproject(text, rel)
    if name == "Cargo.toml":
        return _parse_cargo(text, rel)
    if name == "go.mod":
        return _parse_gomod(text, rel)
    if name == "composer.json":
        return _parse_composer_json(text, rel)
    if name == "pom.xml":
        return _parse_pom_xml(text, rel)
    if name in ("build.gradle", "build.gradle.kts"):
        return _parse_gradle(text, rel)
    if name.endswith(".csproj"):
        return _parse_csproj(text, rel)
    return []


def _parse_package_json(text: str, rel: str) -> list[dict[str, str]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    out: list[dict[str, str]] = []
    for sec in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        block = data.get(sec)
        if not isinstance(block, dict):
            continue
        for name, ver in block.items():
            out.append({"ecosystem": "npm", "name": str(name), "spec": str(ver), "source": rel, "section": sec})
    return out


def _parse_requirements(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for line in text.splitlines():
        clean = line.split("#", 1)[0].strip()
        if not clean or clean.startswith("-"):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*(.*)$", clean)
        if match:
            out.append(
                {
                    "ecosystem": "pypi",
                    "name": match.group(1),
                    "spec": match.group(2).strip(),
                    "source": rel,
                    "section": "dependencies",
                }
            )
    return out


def _parse_pep508_spec(entry: str) -> tuple[str, str] | None:
    clean = entry.split(";", 1)[0].strip()
    if not clean:
        return None
    match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*(.*)$", clean)
    if not match:
        return None
    name = match.group(1)
    if name.lower() in ("python", "requires-python"):
        return None
    return name, match.group(2).strip()


def _parse_pyproject(text: str, rel: str) -> list[dict[str, str]]:
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except Exception:
            data = None
        if isinstance(data, dict):
            out: list[dict[str, str]] = []
            project = data.get("project") if isinstance(data.get("project"), dict) else {}
            for dep in project.get("dependencies") or []:
                parsed = _parse_pep508_spec(str(dep))
                if parsed:
                    out.append({"ecosystem": "pypi", "name": parsed[0], "spec": parsed[1], "source": rel, "section": "dependencies"})

            opt = project.get("optional-dependencies")
            if isinstance(opt, dict):
                for group, deps in opt.items():
                    sec = "devDependencies" if any(k in str(group).lower() for k in ("dev", "test", "lint", "doc")) else "optionalDependencies"
                    for dep in deps or []:
                        parsed = _parse_pep508_spec(str(dep))
                        if parsed:
                            out.append({"ecosystem": "pypi", "name": parsed[0], "spec": parsed[1], "source": rel, "section": sec})

            dep_groups = data.get("dependency-groups")
            if isinstance(dep_groups, dict):
                for group, deps in dep_groups.items():
                    for dep in deps or []:
                        if isinstance(dep, str):
                            parsed = _parse_pep508_spec(dep)
                            if parsed:
                                out.append({"ecosystem": "pypi", "name": parsed[0], "spec": parsed[1], "source": rel, "section": "devDependencies"})

            tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
            poetry = tool.get("poetry") if isinstance(tool.get("poetry"), dict) else {}
            if isinstance(poetry.get("dependencies"), dict):
                for name, val in poetry["dependencies"].items():
                    if str(name).lower() == "python":
                        continue
                    spec = str(val.get("version") or "") if isinstance(val, dict) else str(val)
                    out.append({"ecosystem": "pypi", "name": str(name), "spec": spec, "source": rel, "section": "dependencies"})
            if isinstance(poetry.get("dev-dependencies"), dict):
                for name, val in poetry["dev-dependencies"].items():
                    spec = str(val.get("version") or "") if isinstance(val, dict) else str(val)
                    out.append({"ecosystem": "pypi", "name": str(name), "spec": spec, "source": rel, "section": "devDependencies"})
            if isinstance(poetry.get("group"), dict):
                for gname, gdata in poetry["group"].items():
                    if isinstance(gdata, dict) and isinstance(gdata.get("dependencies"), dict):
                        sec = "devDependencies" if any(k in str(gname).lower() for k in ("dev", "test", "lint")) else "optionalDependencies"
                        for name, val in gdata["dependencies"].items():
                            spec = str(val.get("version") or "") if isinstance(val, dict) else str(val)
                            out.append({"ecosystem": "pypi", "name": str(name), "spec": spec, "source": rel, "section": sec})
            return out

    # Python 3.10 fallback (no tomllib)
    out = []
    for match in re.finditer(r'["\']([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*([<>=!~][^"\']*)?["\']', text):
        name = match.group(1)
        if name.lower() in ("python", "requires-python") or "." in name:
            continue
        if match.group(2):
            out.append({"ecosystem": "pypi", "name": name, "spec": match.group(2).strip(), "source": rel, "section": "dependencies"})
    return out


def _parse_cargo(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    section: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            low = stripped.lower()
            if "dev-dependencies" in low or "build-dependencies" in low:
                section = "devDependencies"
            elif "dependencies" in low:
                section = "dependencies"
            else:
                section = None
            continue
        if section and "=" in stripped and not stripped.startswith("#"):
            name, raw_spec = stripped.split("=", 1)
            spec = raw_spec.strip()
            ver_match = re.search(r'version\s*=\s*"([^"]+)"', spec)
            if ver_match:
                spec = ver_match.group(1)
            else:
                spec = spec.strip("\"'")[:40]
            out.append({"ecosystem": "crates", "name": name.strip(), "spec": spec, "source": rel, "section": section})
    return out


def _parse_gomod(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for match in re.finditer(r"^\s*(?:require\s+)?([a-z0-9.-]+\.[a-z]{2,}/\S+)\s+(v\S+)", text, re.MULTILINE):
        out.append({"ecosystem": "go", "name": match.group(1), "spec": match.group(2), "source": rel, "section": "dependencies"})
    return out


def _parse_composer_json(text: str, rel: str) -> list[dict[str, str]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    out: list[dict[str, str]] = []
    for key, sec in (("require", "dependencies"), ("require-dev", "devDependencies")):
        block = data.get(key)
        if not isinstance(block, dict):
            continue
        for name, ver in block.items():
            low = str(name).lower()
            if low == "php" or low.startswith(("ext-", "lib-")):
                continue
            out.append({"ecosystem": "packagist", "name": str(name), "spec": str(ver), "source": rel, "section": sec})
    return out


def _strip_xml_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_pom_xml(text: str, rel: str) -> list[dict[str, str]]:
    try:
        root_el = ET.fromstring(text)
    except ET.ParseError:
        return []
    out: list[dict[str, str]] = []
    for el in root_el.iter():
        if _strip_xml_ns(el.tag) != "dependency":
            continue
        fields: dict[str, str] = {}
        for child in el:
            fields[_strip_xml_ns(child.tag)] = (child.text or "").strip()
        gid = fields.get("groupId", "")
        aid = fields.get("artifactId", "")
        if not aid:
            continue
        name = f"{gid}:{aid}" if gid else aid
        scope = fields.get("scope", "").lower()
        if fields.get("optional", "").lower() == "true":
            sec = "optionalDependencies"
        elif scope in ("test", "provided"):
            sec = "devDependencies"
        else:
            sec = "dependencies"
        out.append({"ecosystem": "maven", "name": name, "spec": fields.get("version", ""), "source": rel, "section": sec})
    return out


_GRADLE_DEP_RE = re.compile(
    r"""^\s*(?P<cfg>[a-zA-Z0-9_]+)\s*\(?\s*['"](?P<coord>[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+(?::[^'"]+)?)['"]\s*\)?""",
    re.MULTILINE,
)


def _parse_gradle(text: str, rel: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for match in _GRADLE_DEP_RE.finditer(text):
        cfg = match.group("cfg")
        cfg_l = cfg.lower()
        if not any(tok in cfg_l for tok in ("implementation", "api", "compile", "runtime", "kapt", "ksp", "annotationprocessor")):
            continue
        parts = match.group("coord").split(":")
        name = f"{parts[0]}:{parts[1]}"
        ver = parts[2] if len(parts) >= 3 else ""
        if "test" in cfg_l:
            sec = "devDependencies"
        elif "compileonly" in cfg_l:
            sec = "peerDependencies"
        else:
            sec = "dependencies"
        out.append({"ecosystem": "maven", "name": name, "spec": ver, "source": rel, "section": sec})
    return out


def _parse_csproj(text: str, rel: str) -> list[dict[str, str]]:
    try:
        root_el = ET.fromstring(text)
    except ET.ParseError:
        return []
    out: list[dict[str, str]] = []
    for el in root_el.iter():
        if _strip_xml_ns(el.tag) != "PackageReference":
            continue
        name = (el.attrib.get("Include") or el.attrib.get("Update") or "").strip()
        if not name:
            continue
        ver = (el.attrib.get("Version") or "").strip()
        private_assets = (el.attrib.get("PrivateAssets") or "").strip().lower()
        for child in el:
            ctag = _strip_xml_ns(child.tag)
            if ctag == "Version" and not ver:
                ver = (child.text or "").strip()
            elif ctag == "PrivateAssets" and not private_assets:
                private_assets = (child.text or "").strip().lower()
        sec = "devDependencies" if private_assets == "all" else "dependencies"
        out.append({"ecosystem": "nuget", "name": name, "spec": ver, "source": rel, "section": sec})
    return out


def _lookup_local_npm_meta(
    pkg_name: str,
    root: Path,
    manifest_sources: list[str],
    cache: dict[str, str],
) -> str:
    """Read description + keywords from locally installed node_modules/<pkg>/package.json without walking."""
    key = pkg_name.lower()
    if key in cache:
        return cache[key]

    candidate_dirs: list[Path] = []
    seen_dirs: set[Path] = set()
    for src in manifest_sources:
        parent = (root / src).parent
        if parent not in seen_dirs:
            seen_dirs.add(parent)
            candidate_dirs.append(parent)
    if root not in seen_dirs:
        candidate_dirs.append(root)

    meta_text = ""
    for base in candidate_dirs:
        pkg_file = base / "node_modules" / Path(*pkg_name.split("/")) / "package.json"
        if pkg_file.is_file():
            try:
                data = json.loads(pkg_file.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict):
                    desc = str(data.get("description") or "")
                    kws = " ".join(str(k) for k in (data.get("keywords") or []) if isinstance(k, str))
                    meta_text = f"{desc} {kws}".strip().lower()
                    break
            except (OSError, json.JSONDecodeError):
                continue

    cache[key] = meta_text
    return meta_text


def _match_query_for_dep(
    dep: dict[str, Any],
    tokens: list[str],
    root: Path,
    npm_meta_cache: dict[str, str],
) -> str | None:
    """Match a dependency against query tokens by name, capability synonyms, or local node_modules metadata."""
    name_l = dep["name"].lower()
    if any(tok in name_l for tok in tokens):
        return "name"

    lookup_terms = list(tokens)
    if len(tokens) > 1:
        lookup_terms.append("".join(tokens))
    for tok in tokens:
        if len(tok) > 3 and tok.endswith("s"):
            lookup_terms.append(tok[:-1])

    for term in lookup_terms:
        synonym_pkgs = CAPABILITY_SYNONYMS.get(term)
        if synonym_pkgs and name_l in synonym_pkgs:
            return f"capability:{term}"

    if dep["ecosystem"] == "npm":
        sources = [occ["source"] for occ in dep.get("occurrences") or []]
        local_meta = _lookup_local_npm_meta(dep["name"], root, sources, npm_meta_cache)
        if local_meta:
            for tok in tokens:
                if re.search(rf"\b{re.escape(tok)}\b", local_meta):
                    return f"local_description:{tok}"

    return None


def match_scanned_deps(
    dependencies: list[dict[str, Any]],
    query: str,
    workspace: str | Path,
) -> list[dict[str, Any]]:
    """Filter an already-scanned dependency list against a query using name, synonyms, or local node_modules metadata."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) >= 2]
    if not tokens:
        return list(dependencies)
    root = Path(workspace).resolve()
    npm_meta_cache: dict[str, str] = {}
    matched: list[dict[str, Any]] = []
    for dep in dependencies:
        reason = _match_query_for_dep(dep, tokens, root, npm_meta_cache)
        if reason:
            copy_dep = dict(dep)
            copy_dep["match_reason"] = reason
            matched.append(copy_dep)
    return matched


def scan_workspace_deps(workspace: str | Path, query: str = "") -> dict[str, Any]:
    """Recursively scan workspace manifests, detect version drift, and match by name or capability."""
    root = Path(workspace).resolve()
    if not root.exists():
        return {"workspace": str(root), "error": "workspace_not_found", "dependencies": []}

    manifests, workspace_globs, truncated = _find_manifests(root)
    raw_deps: list[dict[str, str]] = []
    for manifest in manifests:
        raw_deps.extend(_parse_manifest(manifest, root))

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in raw_deps:
        key = (entry["ecosystem"], entry["name"].lower())
        occ = {
            "source": entry["source"],
            "spec": entry["spec"],
            "section": entry.get("section", "dependencies"),
        }
        if key not in grouped:
            grouped[key] = {
                "ecosystem": entry["ecosystem"],
                "name": entry["name"],
                "spec": entry["spec"],
                "source": entry["source"],
                "sections": [],
                "versions": [],
                "has_drift": False,
                "occurrence_count": 0,
                "occurrences": [],
            }
        rec = grouped[key]
        rec["occurrences"].append(occ)
        rec["occurrence_count"] = len(rec["occurrences"])
        if occ["section"] not in rec["sections"]:
            rec["sections"].append(occ["section"])
        spec_clean = occ["spec"].strip()
        if spec_clean and spec_clean not in rec["versions"]:
            rec["versions"].append(spec_clean)
        rec["has_drift"] = len(rec["versions"]) > 1

    ordered = sorted(grouped.values(), key=lambda d: (d["ecosystem"], d["name"].lower()))

    if query.strip():
        ordered = match_scanned_deps(ordered, query, root)

    drifting = [
        {
            "ecosystem": d["ecosystem"],
            "name": d["name"],
            "versions": d["versions"],
            "occurrence_count": d["occurrence_count"],
        }
        for d in ordered
        if d["has_drift"]
    ]

    result: dict[str, Any] = {
        "workspace": str(root),
        "query": query,
        "count": len(ordered),
        "manifests_scanned": len(manifests),
        "workspace_globs": workspace_globs,
        "package_managers": detect_package_managers(root),
        "drift_count": len(drifting),
        "drifting": drifting,
        "dependencies": ordered,
    }
    if truncated:
        result["truncated"] = True
    return result
