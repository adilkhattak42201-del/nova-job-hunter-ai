"""RSS / Atom job-feed provider (Milestone 3).

RSS feeds are an *authorized*, publisher-approved way to read job listings -
no HTML scraping is involved. Any RSS/Atom feed of jobs can be wrapped with
:class:`RssJobProvider` (e.g. We Work Remotely, RemoteOK, Python.org jobs).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Callable

import feedparser

from core.categories import is_remote_job
from core.extractors import clean_text, html_to_text, looks_like_salary
from core.skills import extract_skills
from discovery.base import DiscoveryQuery, JobPosting, JobProvider, posting_matches

# "Company: Title"  |  "Title at Company"  |  "Company — Title"
_COMPANY_COLON_RE = re.compile(r"^(?P<company>[^:]{2,60}):\s*(?P<title>.+)$")
_COMPANY_AT_RE = re.compile(r"^(?P<title>.+?)\s+at\s+(?P<company>[^|–-]{2,60})$", re.IGNORECASE)


def split_title_company(raw_title: str) -> tuple[str, str]:
    """Best-effort split of a combined feed title into ``(title, company)``."""
    title = clean_text(raw_title or "").replace("\n", " ").strip()
    if not title:
        return "", ""

    match = _COMPANY_AT_RE.match(title)
    if match:
        return match.group("title").strip(), match.group("company").strip()

    match = _COMPANY_COLON_RE.match(title)
    if match:
        # "Company: Title" is by far the most common feed convention.
        return match.group("title").strip(), match.group("company").strip()

    return title, ""


def _entry_datetime(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
    # Fallback: parse string dates (pubDate/published/updated)
    for key in ("published", "pubDate", "updated", "dc_date"):
        raw = entry.get(key)
        if not raw:
            continue
        try:
            from email.utils import parsedate_to_datetime

            dt = parsedate_to_datetime(str(raw))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            pass
        try:
            # ISO-ish fallback
            text = str(raw).strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            continue
    return None


class RssJobProvider(JobProvider):
    """Wraps a single RSS/Atom job feed."""

    def __init__(
        self,
        name: str,
        feed_url: str,
        *,
        default_remote: bool = True,
        fetcher: Callable[[str], object] | None = None,
    ) -> None:
        self.name = name
        self._feed_url = feed_url
        self._default_remote = default_remote
        self._fetcher = fetcher

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        feed = self._fetch(self._feed_url)
        postings = self.postings_from_feed(feed)
        matched = [p for p in postings if posting_matches(p, query)]
        return matched[: query.limit]

    def postings_from_feed(self, feed) -> list[JobPosting]:
        """Convert a parsed feed (feedparser result) into postings."""
        postings: list[JobPosting] = []
        for entry in getattr(feed, "entries", []) or []:
            posting = self._entry_to_posting(entry)
            if posting.is_meaningful():
                postings.append(posting)
        return postings

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _fetch(self, url: str):
        if self._fetcher is not None:
            return self._fetcher(url)
        return feedparser.parse(url)

    def _entry_to_posting(self, entry) -> JobPosting:
        raw_title = entry.get("title", "") or ""
        title, company = split_title_company(raw_title)

        raw_summary = entry.get("summary") or entry.get("description") or ""
        description = html_to_text(raw_summary) if "<" in raw_summary else clean_text(raw_summary)

        tags = [getattr(tag, "term", "") for tag in (entry.get("tags") or [])]
        tags = [clean_text(tag) for tag in tags if tag]

        location = clean_text(entry.get("location", "") or "")
        remote = self._default_remote or is_remote_job(location, title, description, tags)

        salary = ""
        for line in description.split("\n"):
            if looks_like_salary(line):
                salary = line.strip()
                break

        combined = f"{title}\n{description}\n{', '.join(tags)}"
        return JobPosting(
            title=title,
            company=company,
            location=location,
            description=description,
            url=(entry.get("link") or "").strip(),
            salary=salary,
            skills=extract_skills(combined),
            tags=tags,
            posted_at=_entry_datetime(entry),
            source=self.name,
            is_remote=remote,
        )
