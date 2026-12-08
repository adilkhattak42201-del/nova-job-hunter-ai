"""Normalisation utilities powering duplicate detection.

Jobs scraped from different alerts (or the same job appearing in several
emails) must collapse to a single database row. We normalise three signals:

* **URL**  -> canonical, tracking parameters stripped (platform aware).
* **Company name** -> lowercased, legal suffixes removed.
* **Job title** -> lowercased, punctuation / parentheticals removed.

A fourth "*fingerprint*" combines company + title + location and is used as a
secondary identity when a job has no URL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse, urlunparse

_COMPANY_LEGAL_SUFFIXES = frozenset(
    {
        "inc", "incorporated", "llc", "l.l.c", "ltd", "limited", "corp",
        "corporation", "co", "company", "gmbh", "pvt", "private", "plc",
        "llp", "sa", "s.a", "ag", "bv", "b.v", "srl", "s.r.l", "pte", "pty",
        "oy", "ab", "as", "spa", "s.p.a",
    }
)

_WS_RE = re.compile(r"\s+")
_PARENTHETICAL_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_COMPANY_CLEAN_RE = re.compile(r"[^\w\s&+#]")
_TITLE_CLEAN_RE = re.compile(r"[^\w\s+#]")
_LOCATION_CLEAN_RE = re.compile(r"[^\w\s,+#]")

_LINKEDIN_JOB_ID_RE = re.compile(r"/jobs/view/(\d+)", re.IGNORECASE)
_INDEED_JK_RE = re.compile(r"[?&]jk=([A-Za-z0-9_-]+)", re.IGNORECASE)


@dataclass(frozen=True)
class DedupKeys:
    """Container for all normalised identity signals of a job."""

    normalized_url: str = ""
    normalized_company: str = ""
    normalized_title: str = ""
    normalized_location: str = ""
    dedup_url: str | None = None
    dedup_ctl: str | None = None


def normalize_url(url: str) -> str:
    """Return a canonical form of ``url`` with tracking noise removed."""
    if not url:
        return ""
    url = url.strip()
    if not url:
        return ""

    try:
        parsed = urlparse(url)
    except ValueError:
        return url.lower()

    host = parsed.netloc.lower()

    # LinkedIn job links: keep the numeric job id only.
    if "linkedin.com" in host:
        match = _LINKEDIN_JOB_ID_RE.search(parsed.path)
        if match:
            return f"https://www.linkedin.com/jobs/view/{match.group(1)}"

    # Indeed job links: keep the "jk" (job key) parameter only.
    if "indeed.com" in host:
        query = parse_qs(parsed.query)
        jk_values = query.get("jk")
        if jk_values:
            return f"https://www.indeed.com/viewjob?jk={jk_values[0]}"

    # Generic URL: drop query string + fragment, strip trailing slash.
    if parsed.scheme and parsed.netloc:
        generic_host = host[4:] if host.startswith("www.") else host
        path = parsed.path.rstrip("/")
        return urlunparse(("https", generic_host, path, "", "", ""))

    # Relative / malformed URL - fall back to a lowercased trimmed string.
    return url.lower().rstrip("/")


def normalize_company(name: str) -> str:
    """Lowercase a company name and strip legal-entity suffixes."""
    if not name:
        return ""
    text = name.lower().strip()
    text = _PARENTHETICAL_RE.sub(" ", text)
    text = _COMPANY_CLEAN_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    tokens = [token for token in text.split(" ") if token and token not in _COMPANY_LEGAL_SUFFIXES]
    return " ".join(tokens).strip()


def normalize_title(title: str) -> str:
    """Lowercase a job title and remove punctuation / parentheticals."""
    if not title:
        return ""
    text = title.lower().strip()
    text = _PARENTHETICAL_RE.sub(" ", text)
    text = _TITLE_CLEAN_RE.sub(" ", text)
    return _WS_RE.sub(" ", text).strip()


def normalize_location(location: str) -> str:
    """Lowercase a location string and squash whitespace."""
    if not location:
        return ""
    text = location.lower().strip()
    text = _LOCATION_CLEAN_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    return text.strip(",").strip()


def compute_dedup_keys(
    *,
    job_url: str = "",
    company_name: str = "",
    job_title: str = "",
    location: str = "",
) -> DedupKeys:
    """Compute every normalised identity signal for a job."""
    normalized_url = normalize_url(job_url)
    normalized_company = normalize_company(company_name)
    normalized_title = normalize_title(job_title)
    normalized_location = normalize_location(location)

    dedup_url = normalized_url or None

    dedup_ctl: str | None = None
    if normalized_company and normalized_title:
        dedup_ctl = "|".join([normalized_company, normalized_title, normalized_location])

    return DedupKeys(
        normalized_url=normalized_url,
        normalized_company=normalized_company,
        normalized_title=normalized_title,
        normalized_location=normalized_location,
        dedup_url=dedup_url,
        dedup_ctl=dedup_ctl,
    )
