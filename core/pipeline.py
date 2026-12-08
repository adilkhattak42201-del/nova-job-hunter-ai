"""End-to-end collection pipeline: fetch -> parse -> validate -> store.

Responsibilities
----------------
* **Incremental sync** - only emails absent from the processing history are
  fetched/parsed (unless ``force=True``), so a run is cheap and idempotent.
* **Processing history** - every email is recorded with a status
  (``success`` / ``failed`` / ``needs_review``) for auditing and restart safety.
* **Retries** - transient Gmail/network errors are retried inside the client.
* **Validation + confidence** - each job is sanitised, validated and scored
  before persistence; missing fields stay empty (never invented).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from config.logging_config import get_logger
from config.settings import Settings, get_settings
from core.confidence import compute_confidence
from core.models import ParsedJob, RawEmail
from core.parser import EmailParser
from core.status import ProcessingStatus
from core.validation import validate_and_clean
from database.history import EmailHistoryRepository, EmailMeta
from database.models import utcnow
from database.repository import JobRepository

# Sync-state keys written after each run.
_STATE_LAST_RUN_AT = "last_run_at"
_STATE_TOTAL_PROCESSED = "total_processed"


@dataclass
class CollectionSummary:
    """Aggregate statistics for a single collection run."""

    emails_fetched: int = 0
    emails_with_jobs: int = 0
    emails_already_processed: int = 0
    emails_failed: int = 0
    emails_needs_review: int = 0
    total_jobs_found: int = 0
    jobs_saved: int = 0
    duplicates_skipped: int = 0
    jobs_skipped: int = 0
    jobs_invalid: int = 0
    jobs_low_confidence: int = 0
    duration_seconds: float = 0.0
    platform_breakdown: dict[str, int] = field(default_factory=dict)
    saved_job_ids: list[int] = field(default_factory=list)
    parsed_jobs: list[ParsedJob] = field(default_factory=list)


class JobCollectionPipeline:
    """Coordinates Gmail fetching, email parsing, validation and persistence."""

    def __init__(
        self,
        gmail_client,
        repository: JobRepository,
        history_repository: EmailHistoryRepository | None = None,
        parser: EmailParser | None = None,
    ) -> None:
        self._gmail = gmail_client
        self._repository = repository
        self._history = history_repository
        self._parser = parser or EmailParser()
        self._logger = get_logger("nova.pipeline")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def run(
        self,
        query: str | None = None,
        max_results: int | None = None,
        dry_run: bool = False,
        force: bool = False,
    ) -> CollectionSummary:
        """Run one collection cycle and return a summary.

        Parameters
        ----------
        force:
            When ``True`` (only meaningful with a history repository), emails are
            re-processed even if they already appear in the history.
        """
        settings = get_settings()
        query = query or settings.gmail_query
        max_results = max_results or settings.gmail_max_results
        incremental = bool(self._history) and settings.sync_incremental and not force

        self._logger.info(
            "Starting collection run (max_results=%d, dry_run=%s, incremental=%s).",
            max_results,
            dry_run,
            incremental,
        )
        started = time.perf_counter()
        summary = CollectionSummary()

        emails, failures = self._collect_emails(query, max_results, incremental, summary)

        # Record messages that could not be fetched, even after retries.
        for message_id, error in failures:
            summary.emails_failed += 1
            self._record(message_id, ProcessingStatus.FAILED, error=error)

        summary.emails_fetched = len(emails)
        for source_email in emails:
            self._process_email(source_email, summary, settings, dry_run)

        summary.duration_seconds = round(time.perf_counter() - started, 3)

        if self._history is not None and not dry_run:
            self._history.set_state(_STATE_LAST_RUN_AT, utcnow().isoformat())
            self._history.set_state(_STATE_TOTAL_PROCESSED, str(self._history.count()))

        self._logger.info(
            "Collection finished: fetched=%d found=%d saved=%d duplicates=%d "
            "needs_review=%d failed=%d in %.3fs.",
            summary.emails_fetched,
            summary.total_jobs_found,
            summary.jobs_saved,
            summary.duplicates_skipped,
            summary.emails_needs_review,
            summary.emails_failed,
            summary.duration_seconds,
        )
        return summary

    # ------------------------------------------------------------------ #
    # Fetching
    # ------------------------------------------------------------------ #
    def _collect_emails(
        self,
        query: str,
        max_results: int,
        incremental: bool,
        summary: CollectionSummary,
    ) -> tuple[list[RawEmail], list[tuple[str, str]]]:
        """Return ``(emails, failures)`` honouring incremental-sync settings."""
        if self._history is None:
            # No history repository: behave as a simple one-shot fetch.
            return self._gmail.fetch_job_emails(query, max_results), []

        message_ids = self._gmail.list_message_ids(query, max_results)
        if incremental:
            new_ids = self._history.filter_new(message_ids)
        else:
            new_ids = list(message_ids)

        summary.emails_already_processed = len(message_ids) - len(new_ids)
        if summary.emails_already_processed:
            self._logger.info(
                "Incremental sync: skipping %d already-processed email(s).",
                summary.emails_already_processed,
            )

        return self._gmail.fetch_emails_by_ids(new_ids)

    # ------------------------------------------------------------------ #
    # Per-email processing
    # ------------------------------------------------------------------ #
    def _process_email(
        self,
        email: RawEmail,
        summary: CollectionSummary,
        settings: Settings,
        dry_run: bool,
    ) -> None:
        try:
            platform, jobs = self._parser.parse_email(email)
        except Exception as exc:  # noqa: BLE001 - isolate a single bad email
            self._logger.exception("Failed to parse message %s.", email.message_id)
            summary.emails_failed += 1
            self._record(
                email.message_id,
                ProcessingStatus.FAILED,
                error=str(exc),
                email=email,
            )
            return

        prepared: list[ParsedJob] = []
        for job in jobs:
            clean_job, issues = validate_and_clean(job)
            clean_job.parsing_confidence = compute_confidence(clean_job)
            clean_job.validation_issues = issues
            if not clean_job.is_meaningful():
                summary.jobs_invalid += 1
                continue
            prepared.append(clean_job)

        if prepared:
            summary.emails_with_jobs += 1
        summary.total_jobs_found += len(prepared)
        summary.platform_breakdown[platform] = (
            summary.platform_breakdown.get(platform, 0) + len(prepared)
        )
        summary.parsed_jobs.extend(prepared)

        low_confidence = sum(
            1 for job in prepared if job.parsing_confidence < settings.min_confidence
        )
        summary.jobs_low_confidence += low_confidence

        if dry_run:
            return

        if prepared:
            batch = self._repository.save_many(prepared)
            summary.jobs_saved += batch.created
            summary.duplicates_skipped += batch.duplicates
            summary.jobs_skipped += batch.skipped
            summary.saved_job_ids.extend(batch.saved_job_ids)

        status = self._resolve_status(prepared, low_confidence)
        if status == ProcessingStatus.NEEDS_REVIEW:
            summary.emails_needs_review += 1
        self._record(email.message_id, status, job_count=len(prepared), email=email)

    @staticmethod
    def _resolve_status(prepared: list[ParsedJob], low_confidence: int) -> str:
        """Decide the processing status for a single email."""
        if not prepared:
            return ProcessingStatus.NEEDS_REVIEW
        if low_confidence:
            return ProcessingStatus.NEEDS_REVIEW
        return ProcessingStatus.SUCCESS

    # ------------------------------------------------------------------ #
    # History helper
    # ------------------------------------------------------------------ #
    def _record(
        self,
        message_id: str,
        status: str,
        *,
        job_count: int = 0,
        error: str | None = None,
        email: RawEmail | None = None,
    ) -> None:
        """Persist a processing-history entry (no-op without a history repo)."""
        if self._history is None or not message_id:
            return

        meta = None
        if email is not None:
            meta = EmailMeta(
                message_id=email.message_id,
                thread_id=email.thread_id or "",
                subject=email.subject or "",
                sender=email.sender or "",
                received_at=email.date,
                snippet=(email.snippet or "")[:512],
            )
        else:
            meta = EmailMeta(message_id=message_id)

        try:
            self._history.record(
                message_id, status, meta=meta, job_count=job_count, error=error
            )
        except Exception:  # noqa: BLE001 - history must never break collection
            self._logger.exception("Failed to record processing history for %s.", message_id)
