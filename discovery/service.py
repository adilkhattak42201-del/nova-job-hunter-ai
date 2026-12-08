"""Discovery orchestration: query -> providers -> score -> store (Milestone 3).

``DiscoveryService`` runs one or more authorized providers, converts each
:class:`~discovery.base.JobPosting` into a :class:`~core.models.ParsedJob`,
optionally scores it against the user's CV, de-duplicates and persists it via
the existing :class:`~database.repository.JobRepository`.

Duplicate prevention reuses the Milestone 1 machinery (``dedup_url`` /
``dedup_ctl``), so a job found by two providers - or already collected from a
Gmail alert - is stored exactly once.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from config.logging_config import get_logger
from core.categories import detect_category, is_allowed_location, is_remote_job
from core.confidence import compute_confidence
from core.matcher import JobMatcher
from core.models import ParsedJob
from core.normalizer import normalize_url
from core.validation import validate_and_clean
from database.repository import JobRepository
from discovery.api_providers import (
    ArbeitnowProvider,
    GitHubIssueProvider,
    RemoteOkProvider,
    RemotiveProvider,
)
from discovery.base import (
    DiscoveryQuery,
    JobPosting,
    JobProvider,
    ProviderResult,
)
from discovery.rss_provider import RssJobProvider

# Public RSS feeds (publisher-provided - not scraping).
_WWR_FEED = "https://weworkremotely.com/categories/remote-programming-jobs.rss"
_PYTHON_JOBS_FEED = "https://www.python.org/jobs/feed/rss/"


def build_default_providers() -> dict[str, JobProvider]:
    """Return default provider registry.

    Karachi-only mode: foreign/remote-only boards are disabled from automatic discovery.
    Jobs should come from connected Gmail alerts and WhatsApp groups.
    """
    return {}


def create_default_discovery_service(
    repository: JobRepository,
    *,
    gmail_runner=None,
    matcher: JobMatcher | None = None,
) -> "DiscoveryService":
    """Build a :class:`DiscoveryService` with the default providers + matcher."""
    return DiscoveryService(
        repository,
        providers=build_default_providers(),
        matcher=matcher or _default_matcher(),
        gmail_runner=gmail_runner,
    )


def _default_matcher() -> JobMatcher | None:
    """Return the settings-driven matcher, or ``None`` if it cannot be built."""
    try:
        from core.matcher import create_default_matcher

        return create_default_matcher()
    except Exception:  # noqa: BLE001 - a missing CV/API key must not break search
        return None


@dataclass
class DiscoverySummary:
    """Aggregate result of a single discovery run."""

    query_title: str = ""
    query_location: str = ""
    remote_only: bool = False
    audience: str = "self"
    total_found: int = 0
    jobs_saved: int = 0
    duplicates_skipped: int = 0
    jobs_skipped: int = 0
    jobs_scored: int = 0
    provider_results: list[ProviderResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    saved_job_ids: list[int] = field(default_factory=list)
    matching_engine: str = ""
    duration_seconds: float = 0.0

    @property
    def providers_ok(self) -> int:
        return sum(1 for result in self.provider_results if result.ok)

    @property
    def providers_total(self) -> int:
        return len(self.provider_results)


class DiscoveryService:
    """Coordinates job discovery from authorized providers + Gmail alerts."""

    def __init__(
        self,
        repository: JobRepository,
        *,
        providers: dict[str, JobProvider] | None = None,
        matcher: JobMatcher | None = None,
        gmail_runner=None,
    ) -> None:
        self._repository = repository
        self._providers = providers if providers is not None else build_default_providers()
        self._matcher = matcher
        self._gmail_runner = gmail_runner
        self._logger = get_logger("nova.discovery")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    @property
    def provider_names(self) -> list[str]:
        return list(self._providers.keys())

    def search(
        self,
        query: DiscoveryQuery,
        *,
        matcher: JobMatcher | None = None,
        include_gmail: bool = False,
    ) -> DiscoverySummary:
        """Run a discovery search and persist the results."""
        started = time.perf_counter()
        matcher = matcher or self._matcher

        summary = DiscoverySummary(
            query_title=query.title,
            query_location=query.location,
            remote_only=query.remote,
            audience=query.audience,
            matching_engine=self._engine_label(matcher),
        )

        selected = self._select_providers(query.providers)
        collected: list[JobPosting] = []
        for provider in selected:
            result = self._run_provider(provider, query)
            summary.provider_results.append(result)
            if result.error:
                summary.errors.append(f"{result.provider}: {result.error}")
            collected.extend(result.postings)

        if include_gmail and self._gmail_runner is not None:
            self._run_gmail(summary)

        summary.total_found = len(collected)

        saved = self._persist(collected, matcher, summary, query)
        summary.jobs_saved += saved
        summary.duration_seconds = round(time.perf_counter() - started, 3)

        self._logger.info(
            "Discovery finished: providers=%d found=%d saved=%d duplicates=%d in %.3fs.",
            len(selected),
            summary.total_found,
            summary.jobs_saved,
            summary.duplicates_skipped,
            summary.duration_seconds,
        )
        return summary

    # ------------------------------------------------------------------ #
    # Providers
    # ------------------------------------------------------------------ #
    def _select_providers(self, names: tuple[str, ...]) -> list[JobProvider]:
        if not names:
            return list(self._providers.values())
        return [self._providers[name] for name in names if name in self._providers]

    def _run_provider(self, provider: JobProvider, query: DiscoveryQuery) -> ProviderResult:
        try:
            postings = provider.search(query)
            return ProviderResult(provider=provider.name, postings=postings)
        except Exception as exc:  # noqa: BLE001 - isolate a bad provider
            self._logger.warning("Provider '%s' failed: %s", provider.name, exc)
            return ProviderResult(provider=provider.name, error=str(exc))

    def _run_gmail(self, summary: DiscoverySummary) -> None:
        """Run the existing Gmail pipeline and fold its result into the summary."""
        try:
            gmail_summary = self._gmail_runner()
        except Exception as exc:  # noqa: BLE001
            self._logger.warning("Gmail alert run failed: %s", exc)
            summary.errors.append(f"Gmail alerts: {exc}")
            return
        saved = int(getattr(gmail_summary, "jobs_saved", 0) or 0)
        summary.jobs_saved += saved
        summary.duplicates_skipped += int(
            getattr(gmail_summary, "duplicates_skipped", 0) or 0
        )
        summary.saved_job_ids.extend(getattr(gmail_summary, "saved_job_ids", []) or [])

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #
    def _persist(
        self,
        postings: list[JobPosting],
        matcher: JobMatcher | None,
        summary: DiscoverySummary,
        query: DiscoveryQuery,
    ) -> int:
        prepared: list[ParsedJob] = []
        seen_urls: set[str] = set()

        for posting in postings:
            canonical = normalize_url(posting.url)
            if canonical and canonical in seen_urls:
                summary.duplicates_skipped += 1
                continue
            if canonical:
                seen_urls.add(canonical)

            job = self._to_parsed_job(posting, matcher, summary, query)
            if job is None:
                summary.jobs_skipped += 1
                continue
            prepared.append(job)

        if not prepared:
            return 0

        batch = self._repository.save_many(prepared)
        summary.duplicates_skipped += batch.duplicates
        summary.jobs_skipped += batch.skipped
        summary.saved_job_ids.extend(batch.saved_job_ids)
        return batch.created

    def _to_parsed_job(
        self,
        posting: JobPosting,
        matcher: JobMatcher | None,
        summary: DiscoverySummary,
        query: DiscoveryQuery,
    ) -> ParsedJob | None:
        category = detect_category(posting.title, posting.description, posting.skills)
        remote = posting.is_remote or is_remote_job(
            posting.location, posting.title, posting.description, posting.tags
        )

        # Final safety net: never persist foreign on-site jobs when the strict
        # Karachi / Pakistan + Remote rule is active.
        if query.strict_location and not is_allowed_location(
            posting.location,
            is_remote=remote,
            description=posting.description,
            title=posting.title,
            strict=True,
        ):
            return None

        # Hard safety: never ingest GitHub issues/PRs/discussions as jobs.
        url = (posting.url or "").lower()
        if "github.com/" in url and any(x in url for x in ("/issues/", "/pull/", "/discussions/")):
            return None

        job = ParsedJob(
            job_title=posting.title,
            company_name=posting.company,
            location=posting.location,
            job_description=posting.description,
            job_url=posting.url,
            application_email=posting.application_email,
            required_skills=list(posting.skills),
            salary=posting.salary,
            employment_type=posting.employment_type,
            source_platform=posting.source or "Discovery",
            email_date=posting.posted_at,
            published_at=posting.posted_at,
            date_verified=bool(posting.posted_at),
            job_category=category,
            is_remote=remote,
            discovery_source=posting.source,
            audience=query.audience,
        )

        clean_job, issues = validate_and_clean(job)
        clean_job.parsing_confidence = compute_confidence(clean_job)
        clean_job.validation_issues = issues
        clean_job.job_category = category
        clean_job.is_remote = remote
        clean_job.discovery_source = posting.source
        clean_job.audience = query.audience

        if not clean_job.is_meaningful():
            return None

        if matcher is not None:
            match = matcher.score(
                title=posting.title,
                description=posting.description,
                skills=posting.skills,
                company=posting.company,
                location=posting.location or "",
            )
            clean_job.match_score = match.score
            clean_job.match_rationale = match.rationale
            if match.score is not None:
                summary.jobs_scored += 1

        return clean_job

    @staticmethod
    def _engine_label(matcher: JobMatcher | None) -> str:
        if matcher is None or not matcher.cv_loaded:
            return "unavailable"
        gemini = getattr(matcher, "_gemini", None)
        if gemini is not None and getattr(gemini, "is_configured", False):
            return "gemini"
        return "heuristic"
