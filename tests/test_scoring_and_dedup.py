"""Unit tests for scoring, license classification, deduplication, and local dep scanning."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from engine import deduplicate_and_rank, format_search_markdown, resolve_ecosystems, scan_workspace_deps
from models import Candidate, classify_license, normalize_repo_url, score_candidate


class TestModelsAndRanking(unittest.TestCase):
    def test_license_classification(self) -> None:
        self.assertEqual(classify_license("MIT"), "permissive")
        self.assertEqual(classify_license("Apache-2.0"), "permissive")
        self.assertEqual(classify_license("MPL-2.0"), "weak-copyleft")
        self.assertEqual(classify_license("LGPL-3.0"), "weak-copyleft")
        self.assertEqual(classify_license("GPL-3.0"), "copyleft")
        self.assertEqual(classify_license("AGPL-3.0-only"), "copyleft")
        self.assertEqual(classify_license("NOASSERTION"), "unknown")
        self.assertEqual(classify_license(""), "unknown")

    def test_normalize_repo_url(self) -> None:
        self.assertEqual(
            normalize_repo_url("git+https://github.com/Pydantic/Pydantic.git"),
            "github.com/pydantic/pydantic",
        )
        self.assertEqual(
            normalize_repo_url("https://www.github.com/org/tool/"),
            "github.com/org/tool",
        )
        self.assertEqual(normalize_repo_url("https://example.com/foo"), "")

    def test_deduplicate_merges_github_and_npm(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        gh = Candidate(
            name="colinhacks/zod",
            ecosystem="github",
            url="https://github.com/colinhacks/zod",
            repo_url="https://github.com/colinhacks/zod",
            description="TypeScript-first schema validation",
            license="MIT",
            stars=38000,
            updated_at="2026-12-01T00:00:00Z",
        )
        npm = Candidate(
            name="zod",
            ecosystem="npm",
            url="https://www.npmjs.com/package/zod",
            repo_url="git+https://github.com/colinhacks/zod.git",
            install_cmd="npm install zod",
            version="4.0.0",
            monthly_downloads=80_000_000,
            dependents=15000,
            updated_at="2026-12-10T00:00:00Z",
        )
        archived = Candidate(
            name="old/validator",
            ecosystem="github",
            url="https://github.com/old/validator",
            repo_url="https://github.com/old/validator",
            stars=5000,
            license="GPL-3.0",
            archived=True,
            updated_at="2020-01-01T00:00:00Z",
        )
        ranked = deduplicate_and_rank([gh, npm, archived], "schema validation", now=now)
        self.assertEqual(len(ranked), 1)
        merged = ranked[0]
        self.assertEqual(merged.stars, 38000)
        self.assertEqual(merged.monthly_downloads, 80_000_000)
        self.assertEqual(merged.install_cmd, "npm install zod")
        self.assertEqual(sorted(merged.sources), ["github", "npm"])
        self.assertGreater(merged.score, 85.0)

    def test_license_filter_excludes_copyleft(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        mit = Candidate(name="a/mit", ecosystem="github", url="https://github.com/a/mit", license="MIT", stars=500)
        gpl = Candidate(name="b/gpl", ecosystem="github", url="https://github.com/b/gpl", license="AGPL-3.0", stars=5000)
        ranked = deduplicate_and_rank([mit, gpl], "tool", license_filter="no-copyleft", now=now)
        self.assertEqual([c.name for c in ranked], ["a/mit"])

    def test_resolve_ecosystems_routing(self) -> None:
        self.assertEqual(resolve_ecosystems(None, kind="plugin"), ["mcp", "plugins", "npm"])
        self.assertEqual(resolve_ecosystems(None, language="python"), ["pypi", "github"])
        self.assertEqual(resolve_ecosystems(None, language="typescript"), ["npm", "github"])
        self.assertEqual(resolve_ecosystems(None, kind="service"), ["docker", "github"])

    def test_scan_workspace_deps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(
                '{"dependencies": {"zod": "^3.24.0", "next": "15.0.0"}}',
                encoding="utf-8",
            )
            (root / "requirements.txt").write_text("pydantic>=2.0\npdfplumber==0.11.4\n", encoding="utf-8")
            (root / "Cargo.toml").write_text('[dependencies]\nserde = "1.0"\n', encoding="utf-8")

            all_deps = scan_workspace_deps(root)
            names = {d["name"] for d in all_deps["dependencies"]}
            self.assertTrue({"zod", "next", "pydantic", "pdfplumber", "serde"}.issubset(names))

            filtered = scan_workspace_deps(root, query="pdf")
            self.assertEqual([d["name"] for d in filtered["dependencies"]], ["pdfplumber"])

    def test_markdown_format_flags_copyleft(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        c = Candidate(
            name="org/gpltool",
            ecosystem="github",
            url="https://github.com/org/gpltool",
            license="GPL-3.0",
            stars=1200,
            updated_at="2026-12-01T00:00:00Z",
        )
        c.score = score_candidate(c, "gpltool", now=now)
        md = format_search_markdown(
            {"query": "gpltool", "ecosystems": ["github"], "total_found": 1, "results": [c.to_dict(now=now)], "errors": {}}
        )
        self.assertIn("⚠️ GPL-3.0", md)
        self.assertIn("org/gpltool", md)

    def test_word_boundary_relevance_prefers_token_over_substring(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        pdf_lib = Candidate(
            name="pdf-lib",
            ecosystem="npm",
            url="https://www.npmjs.com/package/pdf-lib",
            description="Create and modify documents",
            license="MIT",
            stars=500,
            updated_at="2026-12-01T00:00:00Z",
        )
        spdf = Candidate(
            name="spdf",
            ecosystem="npm",
            url="https://www.npmjs.com/package/spdf",
            description="Unrelated internal utility",
            license="MIT",
            stars=500,
            updated_at="2026-12-01T00:00:00Z",
        )
        s_pdf_lib = score_candidate(pdf_lib, "pdf", now=now)
        s_spdf = score_candidate(spdf, "pdf", now=now)
        self.assertGreater(s_pdf_lib - s_spdf, 10.0)

    def test_mcp_without_metrics_marked_transparently(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        mcp_no_metrics = Candidate(
            name="io.example/postgres-mcp",
            ecosystem="mcp",
            url="https://example.com/mcp",
            install_cmd="npx -y @example/postgres-mcp",
            description="Postgres MCP server",
            updated_at="2026-12-01T00:00:00Z",
            kind="mcp",
        )
        mcp_with_stars = Candidate(
            name="org/postgres-mcp",
            ecosystem="github",
            url="https://github.com/org/postgres-mcp",
            description="Postgres MCP server",
            stars=2500,
            license="MIT",
            updated_at="2026-12-01T00:00:00Z",
            kind="mcp",
        )
        self.assertFalse(mcp_no_metrics.metrics_available)
        self.assertTrue(mcp_with_stars.metrics_available)
        mcp_no_metrics.score = score_candidate(mcp_no_metrics, "postgres", now=now)
        mcp_with_stars.score = score_candidate(mcp_with_stars, "postgres", now=now)
        self.assertGreater(mcp_with_stars.score, mcp_no_metrics.score)

        md = format_search_markdown(
            {
                "query": "postgres",
                "ecosystems": ["mcp"],
                "total_found": 1,
                "results": [mcp_no_metrics.to_dict(now=now)],
                "errors": {},
            }
        )
        self.assertIn("[no metrics]", md)
        self.assertIn("| n/a | n/a |", md)

    def test_scoped_install_cmd_not_truncated_in_markdown(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        long_cmd = "pnpm add @organization-scope/very-long-schema-validation-package"
        c = Candidate(
            name="@organization-scope/very-long-schema-validation-package",
            ecosystem="npm",
            url="https://www.npmjs.com/package/@organization-scope/very-long-schema-validation-package",
            install_cmd=long_cmd,
            license="MIT",
            monthly_downloads=100_000,
            updated_at="2026-12-01T00:00:00Z",
        )
        c.score = score_candidate(c, "schema validation", now=now)
        md = format_search_markdown(
            {"query": "schema validation", "ecosystems": ["npm"], "total_found": 1, "results": [c.to_dict(now=now)], "errors": {}}
        )
        self.assertIn(f"`{long_cmd}`", md)

    def test_resolve_ecosystems_new_languages(self) -> None:
        self.assertEqual(resolve_ecosystems(None, language="java"), ["maven", "github"])
        self.assertEqual(resolve_ecosystems(None, language="kotlin"), ["maven", "github"])
        self.assertEqual(resolve_ecosystems(None, language="csharp"), ["nuget", "github"])
        self.assertEqual(resolve_ecosystems(None, language="ruby"), ["rubygems", "github"])
        self.assertEqual(resolve_ecosystems(None, language="go"), ["go", "github"])
        self.assertEqual(resolve_ecosystems(None, preferred_ecosystems=["npm", "pypi"]), ["npm", "pypi"])


if __name__ == "__main__":
    unittest.main()
