"""URL normalization/extraction helpers for job links."""

from __future__ import annotations

import re
from urllib.parse import quote_plus

_URL_RE = re.compile(r"https?://[^\s<>'\")\]]+", re.IGNORECASE)


_BAD_URL_PARTS = (
    "example.com",
    "localhost",
    "127.0.0.1",
    "missing000",
    "jk=missing",
    "sample",
    "test-job",
)


def clean_url(value: str | None) -> str:
    """Return a normalized http(s) URL or empty string."""
    url = (value or "").strip().strip(").,;\"'")
    if not url:
        return ""
    if url.startswith("www."):
        url = "https://" + url
    if not (url.startswith("http://") or url.startswith("https://")):
        return ""
    lowered = url.lower()
    if any(part in lowered for part in _BAD_URL_PARTS):
        return ""
    return url


def extract_first_url(*values: str | None) -> str:
    """Extract the first http(s) URL from the given values."""
    for value in values:
        if not value:
            continue
        match = _URL_RE.search(str(value))
        if match:
            cleaned = clean_url(match.group(0))
            if cleaned:
                return cleaned
    return ""


def resolve_job_url(
    *,
    url: str | None = None,
    description: str | None = None,
    source: str | None = None,
    title: str | None = None,
    company: str | None = None,
) -> str:
    """Return best usable URL for a job (real URL or empty string)."""
    cleaned = clean_url(url)
    if cleaned:
        return cleaned
    extracted = extract_first_url(description, source)
    if extracted:
        return extracted
    return ""


def google_search_url(title: str | None = None, company: str | None = None) -> str:
    query = " ".join(part for part in [(title or "").strip(), (company or "").strip(), "job apply"] if part).strip()
    if not query:
        query = "Pakistan remote software developer job apply"
    return f"https://www.google.com/search?q={quote_plus(query)}"
