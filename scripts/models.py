"""Data models, license classification, freshness & scoring for oss-scout."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

PERMISSIVE_LICENSES = frozenset(
    {
        "MIT",
        "APACHE-2.0",
        "APACHE 2.0",
        "BSD-2-CLAUSE",
        "BSD-3-CLAUSE",
        "BSD",
        "ISC",
        "0BSD",
        "UNLICENSE",
        "CC0-1.0",
        "ZLIB",
        "BOOST-1.0",
        "BSL-1.0",
        "PSF-2.0",
        "ARTISTIC-2.0",
        "WTFPL",
    }
)
WEAK_COPYLEFT = frozenset(
    {"MPL-2.0", "LGPL-2.1", "LGPL-3.0", "LGPL-2.1-ONLY", "LGPL-3.0-ONLY", "EPL-2.0", "CDDL-1.0"}
)
STRONG_COPYLEFT_PREFIXES = ("GPL", "AGPL", "SSPL", "BUSL", "BSL-1.1", "ELV2", "FSL")

_REPO_RE = re.compile(
    r"(?:https?://|git\+https?://|git@)?(?:www\.)?(github\.com|gitlab\.com|codeberg\.org)[/:]([^/\s]+/[^/\s#?]+)",
    re.IGNORECASE,
)


def normalize_repo_url(url: str | None) -> str:
    """Return canonical lowercase host/owner/repo key or empty string."""
    if not url:
        return ""
    match = _REPO_RE.search(url.strip())
    if not match:
        return ""
    host = match.group(1).lower()
    path = match.group(2).rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    return f"{host}/{path.lower()}"


def classify_license(license_id: str | None) -> str:
    """Classify license into permissive, weak-copyleft, copyleft, or unknown."""
    if not license_id:
        return "unknown"
    norm = license_id.strip().upper().replace(" LICENSE", "")
    if norm in ("NOASSERTION", "OTHER", "UNKNOWN", "NONE", ""):
        return "unknown"
    if norm in PERMISSIVE_LICENSES or any(
        tok in norm for tok in ("MIT", "APACHE-2", "APACHE 2", "BSD", "ISC", "UNLICENSE", "0BSD")
    ):
        return "permissive"
    if any(norm.startswith(p) or p in norm for p in ("MPL", "LGPL", "EPL")):
        return "weak-copyleft"
    if any(norm.startswith(p) or f" {p}" in norm for p in STRONG_COPYLEFT_PREFIXES):
        return "copyleft"
    return "unknown"


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into an aware UTC datetime."""
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def days_since(iso_ts: str | None, now: datetime | None = None) -> int | None:
    """Return whole days elapsed since an ISO-8601 timestamp."""
    dt = parse_iso_datetime(iso_ts)
    if dt is None:
        return None
    ref = now or datetime.now(timezone.utc)
    return max(0, int((ref - dt).total_seconds() // 86400))


def format_age(iso_ts: str | None, now: datetime | None = None) -> str:
    """Format an ISO timestamp as compact relative age (e.g., 12d, 4mo, 2.1y)."""
    age_days = days_since(iso_ts, now=now)
    if age_days is None:
        return "?"
    if age_days < 30:
        return f"{age_days}d"
    if age_days < 365:
        return f"{age_days // 30}mo"
    return f"{age_days / 365.0:.1f}y"


def format_count(n: int | None) -> str:
    """Format large integer metrics compactly (e.g., 12.4k, 1.8M, 2.0B)."""
    if n is None or n <= 0:
        return "-"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def format_bytes(size: int | None) -> str:
    """Format byte counts compactly (e.g., 142 KB, 1.8 MB)."""
    if size is None or size <= 0:
        return "-"
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    if size >= 1_000:
        return f"{size / 1_000:.0f} KB"
    return f"{size} B"


def _tokenize(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


@dataclass
class Candidate:
    """Normalized open-source tool, library, plugin, or MCP server candidate."""

    name: str
    ecosystem: str
    url: str
    description: str = ""
    repo_url: str = ""
    homepage: str = ""
    install_cmd: str = ""
    language: str = ""
    license: str = ""
    version: str = ""
    stars: int = 0
    monthly_downloads: int = 0
    dependents: int = 0
    updated_at: str = ""
    archived: bool = False
    deprecated: bool = False
    topics: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    kind: str = "library"
    score: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.sources:
            self.sources = [self.ecosystem]

    @property
    def canonical_key(self) -> str:
        repo_key = normalize_repo_url(self.repo_url or self.url)
        if repo_key:
            return f"repo:{repo_key}"
        return f"{self.ecosystem}:{self.name.lower().strip()}"

    @property
    def license_tier(self) -> str:
        return classify_license(self.license)

    @property
    def metrics_available(self) -> bool:
        return self.stars > 0 or self.monthly_downloads > 0 or self.dependents > 0

    def to_dict(self, now: datetime | None = None) -> dict[str, Any]:
        return {
            "name": self.name,
            "ecosystem": self.ecosystem,
            "sources": sorted(set(self.sources)),
            "kind": self.kind,
            "score": round(self.score, 1),
            "stars": self.stars,
            "monthly_downloads": self.monthly_downloads,
            "dependents": self.dependents,
            "metrics_available": self.metrics_available,
            "license": self.license or "unknown",
            "license_tier": self.license_tier,
            "version": self.version,
            "updated_at": self.updated_at,
            "age": format_age(self.updated_at, now=now),
            "archived": self.archived,
            "deprecated": self.deprecated,
            "language": self.language,
            "install_cmd": self.install_cmd,
            "url": self.url,
            "repo_url": self.repo_url,
            "description": self.description,
            "topics": self.topics[:8],
        }


def _adoption_points(c: Candidate) -> float:
    star_pts = min(40.0, math.log10(c.stars + 1) * 9.5) if c.stars > 0 else 0.0
    dl_pts = min(40.0, math.log10(c.monthly_downloads + 1) * 5.8) if c.monthly_downloads > 0 else 0.0
    dep_pts = min(10.0, math.log10(c.dependents + 1) * 3.0) if c.dependents > 0 else 0.0
    base = max(star_pts, dl_pts)
    if base == 0.0 and c.ecosystem == "mcp" and not c.deprecated:
        # Transparent readiness signals instead of an opaque placeholder score when no adoption metrics exist.
        readiness = 0.0
        if c.repo_url:
            readiness += 4.0
        if c.install_cmd:
            readiness += 4.0
        if c.version:
            readiness += 2.0
        return readiness
    return min(40.0, base + dep_pts * 0.4)


def _freshness_points(c: Candidate, now: datetime | None = None) -> float:
    age = days_since(c.updated_at, now=now)
    if age is None:
        return 10.0
    if age <= 90:
        return 30.0
    if age <= 180:
        return 25.0
    if age <= 365:
        return 18.0
    if age <= 730:
        return 10.0
    return 2.0


def _relevance_points(c: Candidate, query_tokens: list[str]) -> float:
    """Score query relevance with word-boundary/token weighting over loose substring matches."""
    if not query_tokens:
        return 10.0

    name_l = c.name.lower()
    short_name = name_l.rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    name_tokens = set(_tokenize(name_l))
    topic_tokens = {tok for topic in c.topics for tok in _tokenize(topic)}
    desc_l = c.description.lower()
    desc_tokens = set(_tokenize(desc_l))

    score_sum = 0.0
    name_bonus = 0.0
    for tok in query_tokens:
        if short_name == tok or name_l == tok:
            score_sum += 1.0
            name_bonus += 5.0
        elif tok in name_tokens:
            score_sum += 1.0
            name_bonus += 3.5
        elif tok in topic_tokens:
            score_sum += 0.95
            name_bonus += 1.0
        elif tok in desc_tokens:
            score_sum += 0.9
        elif tok in name_l:
            # Substring inside another word (e.g. "pdf" in "spdf") is heavily discounted.
            score_sum += 0.25
            name_bonus += 0.5
        elif tok in desc_l:
            score_sum += 0.2

    ratio = score_sum / len(query_tokens)
    return min(20.0, ratio * 14.0 + min(6.0, name_bonus))


def _license_points(c: Candidate) -> float:
    tier = c.license_tier
    if tier == "permissive":
        return 10.0
    if tier == "weak-copyleft":
        return 6.0
    if tier == "unknown":
        return 3.0
    return 0.0


def score_candidate(c: Candidate, query: str, now: datetime | None = None) -> float:
    """Compute a 0..100 composite quality/fit score for a candidate."""
    tokens = [t for t in _tokenize(query) if len(t) >= 2]
    total = (
        _adoption_points(c)
        + _freshness_points(c, now=now)
        + _relevance_points(c, tokens)
        + _license_points(c)
    )
    if c.kind in ("plugin", "mcp"):
        name_desc = f"{c.name} {c.description}".lower()
        plugin_signals = ("mcp", "plugin", "extension", "skill", "addon", "add-on")
        if any(sig in name_desc for sig in plugin_signals) or c.ecosystem == "mcp":
            total += 8.0
        else:
            total -= 18.0
    if len(set(c.sources)) > 1:
        total += 4.0
    if c.archived or c.deprecated:
        total -= 45.0
    return max(0.0, min(100.0, round(total, 1)))
