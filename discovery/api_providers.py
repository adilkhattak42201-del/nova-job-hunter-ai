"""Authorized public job-board API providers (Milestone 3).

These providers use **public, documented JSON APIs** - never HTML scraping:

* **Remotive**    - ``https://remotive.com/api/remote-jobs``
* **Arbeitnow**   - ``https://www.arbeitnow.com/api/job-board-api``
* **RemoteOK**    - ``https://remoteok.com/api``

Each provider normalises its payload into :class:`discovery.base.JobPosting`
records. Network/parse failures raise :class:`discovery.base.DiscoveryError`
so the service can isolate a single bad source.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

import requests

from config.logging_config import get_logger
from core.categories import is_remote_job
from core.extractors import (
    clean_text,
    extract_application_email,
    html_to_text,
    looks_like_salary,
)
from core.skills import extract_skills
from discovery.base import (
    DiscoveryError,
    DiscoveryQuery,
    JobPosting,
    JobProvider,
    posting_matches,
)

# RemoteOK (and some boards) reject requests without a descriptive User-Agent.
_USER_AGENT = "NOVA-Job-Hunter-AI/3.0 (+https://localhost)"


def _strip_html(value: str | None) -> str:
    """Return clean text from a possibly-HTML API field."""
    raw = value or ""
    if "<" in raw:
        return html_to_text(raw)
    return clean_text(raw)


def _to_datetime(value) -> datetime | None:
    """Parse an ISO-8601 string or unix timestamp into a UTC datetime."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _format_salary(minimum, maximum, currency: str = "USD") -> str:
    """Format a numeric salary range into a readable string."""
    try:
        low = int(minimum) if minimum not in (None, "") else None
        high = int(maximum) if maximum not in (None, "") else None
    except (TypeError, ValueError):
        return ""
    if low and high and low != high:
        return f"{currency} {low:,} - {high:,}"
    if low:
        return f"{currency} {low:,}"
    if high:
        return f"{currency} {high:,}"
    return ""


class HttpJsonProvider(JobProvider):
    """Shared HTTP-JSON plumbing for API-based providers."""

    def __init__(self, *, timeout: float = 20.0, session: requests.Session | None = None) -> None:
        self._timeout = timeout
        self._session = session or requests.Session()
        self._logger = get_logger(f"nova.discovery.{self.name.lower()}")

    def _get_json(self, url: str, params: dict | None = None):
        try:
            response = self._session.get(
                url,
                params=params,
                headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise DiscoveryError(f"{self.name} request failed: {exc}") from exc

        if response.status_code != 200:
            raise DiscoveryError(
                f"{self.name} API returned HTTP {response.status_code}."
            )
        try:
            return response.json()
        except ValueError as exc:
            raise DiscoveryError(f"{self.name} returned invalid JSON: {exc}") from exc


class RemotiveProvider(HttpJsonProvider):
    """Remotive remote-jobs API."""

    name = "Remotive"
    _URL = "https://remotive.com/api/remote-jobs"

    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        payload = self._get_json(
            self._URL, params={"search": query.title or "", "limit": max(query.limit, 1)}
        )
        postings = [self._to_posting(item) for item in payload.get("jobs", [])]
        postings = [p for p in postings if p.is_meaningful() and posting_matches(p, query)]
        return postings[: query.limit]

    def _to_posting(self, item: dict) -> JobPosting:
        description = _strip_html(item.get("description"))
        title = clean_text(item.get("title", ""))
        tags = [clean_text(tag) for tag in (item.get("tags") or []) if tag]
        location = clean_text(item.get("candidate_required_location", ""))
        combined = f"{title}\n{description}\n{', '.join(tags)}"
        return JobPosting(
            title=title,
            company=clean_text(item.get("company_name", "")),
            location=location,
            description=description,
            url=(item.get("url") or "").strip(),
            salary=clean_text(item.get("salary", "")) or self._salary_from(description),
            employment_type=clean_text(item.get("job_type", "")),
            skills=extract_skills(combined),
            tags=tags,
            posted_at=_to_datetime(item.get("publication_date")),
            source=self.name,
            is_remote=is_remote_job(location or "remote", title, description, tags),
        )

    @staticmethod
    def _salary_from(description: str) -> str:
        for line in description.split("\n"):
            if looks_like_salary(line):
                return line.strip()
        return ""


class ArbeitnowProvider(HttpJsonProvider):
    """Arbeitnow job-board API."""

    name = "Arbeitnow"
    _URL = "https://www.arbeitnow.com/api/job-board-api"

    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        # The API paginates; fetch the first page and filter client-side.
        payload = self._get_json(self._URL)
        postings = [self._to_posting(item) for item in payload.get("data", [])]
        postings = [p for p in postings if p.is_meaningful() and posting_matches(p, query)]
        return postings[: query.limit]

    def _to_posting(self, item: dict) -> JobPosting:
        description = _strip_html(item.get("description"))
        title = clean_text(item.get("title", ""))
        tags = [clean_text(tag) for tag in (item.get("tags") or []) if tag]
        job_types = item.get("job_types") or []
        location = clean_text(item.get("location", ""))
        combined = f"{title}\n{description}\n{', '.join(tags)}"
        remote = bool(item.get("remote")) or is_remote_job(location, title, description, tags)
        return JobPosting(
            title=title,
            company=clean_text(item.get("company_name", "")),
            location=location,
            description=description,
            url=(item.get("url") or "").strip(),
            employment_type=clean_text(", ".join(job_types)) if job_types else "",
            skills=extract_skills(combined),
            tags=tags,
            posted_at=_to_datetime(item.get("created_at")),
            source=self.name,
            is_remote=remote,
        )


class GitHubIssueProvider(JobProvider):
    """Search public GitHub issues for community hiring posts.

    Uses the documented GitHub REST search API (``/search/issues``) - it never
    logs in, scrapes HTML, or uploads any personal data. An optional
    ``GITHUB_TOKEN`` environment variable simply raises the API rate limit.
    """

    name = "GitHub"
    _URL = "https://api.github.com/search/issues"

    def __init__(self, *, timeout: float = 20.0, session: requests.Session | None = None) -> None:
        self._timeout = timeout
        self._session = session or requests.Session()
        self._logger = get_logger("nova.discovery.github")

    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        role = (query.title or "").strip()
        terms = f'{role} (hiring OR vacancy OR "job opening") in:title,body type:issue'
        headers = {
            "User-Agent": _USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = os.getenv("GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            response = self._session.get(
                self._URL,
                params={
                    "q": terms,
                    "sort": "created",
                    "order": "desc",
                    "per_page": min(max(query.limit * 2, 10), 50),
                },
                headers=headers,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise DiscoveryError(f"{self.name} request failed: {exc}") from exc

        if response.status_code != 200:
            raise DiscoveryError(
                f"{self.name} API returned HTTP {response.status_code}."
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise DiscoveryError(f"{self.name} returned invalid JSON: {exc}") from exc

        postings = [
            self._to_posting(item)
            for item in payload.get("items", [])
            if isinstance(item, dict)
        ]
        postings = [p for p in postings if p.is_meaningful() and posting_matches(p, query)]
        return postings[: query.limit]

    def _to_posting(self, item: dict) -> JobPosting:
        body = clean_text(item.get("body") or "")
        title = clean_text(item.get("title") or "")
        # Strip common prefixes such as "[Hiring]" / "HIRING:".
        for prefix in ("[hiring]", "[job]", "hiring:", "job:", "vacancy:"):
            if title.lower().startswith(prefix):
                title = title[len(prefix):].strip(" -:[]")

        repo_url = str(item.get("repository_url") or "")
        company = repo_url.rstrip("/").split("/")[-1] if repo_url else ""
        combined = f"{title}\n{body}"
        return JobPosting(
            title=title,
            company=company,
            location=query_location_hint(body),
            description=body,
            url=str(item.get("html_url") or ""),
            application_email=extract_application_email(body),
            skills=extract_skills(combined),
            posted_at=_to_datetime(item.get("created_at")),
            source=self.name,
            is_remote=is_remote_job("", title, body),
        )


def query_location_hint(text: str) -> str:
    """Return a location string when the text mentions Karachi / Pakistan / Remote."""
    lowered = (text or "").lower()
    for label, needles in (
        ("Remote", ("remote", "work from home", "wfh", "anywhere")),
        ("Karachi, Pakistan", ("karachi",)),
        ("Pakistan", ("pakistan",)),
        ("Lahore, Pakistan", ("lahore",)),
        ("Islamabad, Pakistan", ("islamabad",)),
    ):
        if any(needle in lowered for needle in needles):
            return label
    return ""


class RemoteOkProvider(HttpJsonProvider):
    """RemoteOK public JSON API (returns a list, first item is a legal notice)."""

    name = "RemoteOK"
    _URL = "https://remoteok.com/api"

    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        payload = self._get_json(self._URL)
        if not isinstance(payload, list):
            raise DiscoveryError("RemoteOK returned an unexpected payload shape.")
        postings = [
            self._to_posting(item)
            for item in payload
            if isinstance(item, dict) and item.get("position")
        ]
        postings = [p for p in postings if p.is_meaningful() and posting_matches(p, query)]
        return postings[: query.limit]

    def _to_posting(self, item: dict) -> JobPosting:
        description = _strip_html(item.get("description"))
        title = clean_text(item.get("position", ""))
        tags = [clean_text(tag) for tag in (item.get("tags") or []) if tag]
        location = clean_text(item.get("location", ""))
        combined = f"{title}\n{description}\n{', '.join(tags)}"
        return JobPosting(
            title=title,
            company=clean_text(item.get("company", "")),
            location=location,
            description=description,
            url=(item.get("url") or item.get("apply_url") or "").strip(),
            salary=_format_salary(item.get("salary_min"), item.get("salary_max")),
            skills=extract_skills(combined),
            tags=tags,
            posted_at=_to_datetime(item.get("date") or item.get("epoch")),
            source=self.name,
            is_remote=is_remote_job(location or "remote", title, description, tags),
        )
