"""Core abstractions for the discovery layer (Milestone 3).

A *provider* knows how to fetch job postings from **one** authorized source
(an RSS feed or a public job-board API) and return them as
:class:`JobPosting` records. Providers are deliberately side-effect free: they
only read remote data - persistence and scoring happen in
:class:`discovery.service.DiscoveryService`.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from core.categories import (
    is_allowed_location,
    is_remote_job,
    matches_location,
)

# Default search parameters.
DEFAULT_LOCATION = "Karachi, Pakistan"

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.]{1,}")

class DiscoveryError(RuntimeError):
    """Raised when a provider cannot retrieve or parse its source."""


@dataclass
class DiscoveryQuery:
    """Parameters describing one job search."""

    title: str = ""
    location: str = DEFAULT_LOCATION
    remote: bool = False
    limit: int = 25
    providers: tuple[str, ...] = ()  # empty tuple => every registered provider
    audience: str = "self"  # "self" (Adil) | "other" (jobs for someone else)
    strict_location: bool = True

    def keywords(self) -> list[str]:
        """Return the meaningful lowercase keywords of the title query."""
        return [
            token
            for token in _TOKEN_RE.findall((self.title or "").lower())
            if len(token) >= 2
        ]


@dataclass
class JobPosting:
    """A single job posting discovered from an external source.

    Missing information stays empty - nothing is fabricated. The service
    converts this into a :class:`core.models.ParsedJob` for persistence.
    """

    title: str = ""
    company: str = ""
    location: str = ""
    description: str = ""
    url: str = ""
    application_email: str = ""
    salary: str = ""
    employment_type: str = ""
    skills: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    posted_at: datetime | None = None
    source: str = ""  # provider display name, e.g. "Remotive"
    is_remote: bool = False

    def is_meaningful(self) -> bool:
        return bool(self.title.strip() or self.url.strip())


@dataclass
class ProviderResult:
    """Outcome of querying one provider."""

    provider: str
    postings: list[JobPosting] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class JobProvider(ABC):
    """Base class for a single authorized job source."""

    #: Human-readable provider name (also stored as the job's discovery source).
    name: str = "Provider"

    @abstractmethod
    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        """Return postings matching ``query`` (may raise on network failure)."""


def posting_matches(posting: JobPosting, query: DiscoveryQuery) -> bool:
    """Return ``True`` when ``posting`` satisfies the search request."""
    if query.title:
        keywords = query.keywords()
        haystack = " ".join(
            [
                posting.title,
                posting.company,
                posting.description,
                " ".join(posting.tags),
                " ".join(posting.skills),
            ]
        ).lower()
        if keywords and not any(keyword in haystack for keyword in keywords):
            return False

    remote_flag = posting.is_remote or is_remote_job(posting.location, posting.title, posting.description)

    if query.remote and not remote_flag:
        return False

    # Location filtering. When the query targets Karachi / Pakistan we apply
    # the strict "Karachi, Pakistan or Remote" rule so London / Berlin / SF
    # on-site jobs never leak into the results.
    if query.location:
        query_loc_lower = query.location.lower()
        is_pk_query = "pakistan" in query_loc_lower or "karachi" in query_loc_lower

        if is_pk_query and query.strict_location:
            if not is_allowed_location(
                posting.location,
                is_remote=remote_flag,
                description=posting.description,
                title=posting.title,
                strict=True,
            ):
                return False
        elif not query.remote and posting.location:
            if not (matches_location(posting.location, query.location) or remote_flag):
                return False

    return True
