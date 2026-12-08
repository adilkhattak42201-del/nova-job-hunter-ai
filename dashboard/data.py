"""Data-access bridge between the dashboard and the Milestone 1 SQLite store.

This module contains **no Streamlit imports** on purpose: it is a plain
data-access layer that can be unit tested in isolation. Every value it returns
is read from the database - no statistic is hardcoded and no fake data is
generated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy.orm import sessionmaker

from config.settings import get_settings
from core.confidence import confidence_band
from core.score_bands import is_review_candidate
from core.validation import is_valid_email
from database.applications import ApplicationRepository
from database.approvals import ApprovalRepository
from database.chat import ChatRepository
from database.history import EmailHistoryRepository
from database.models import Application, Job, ProcessedEmail
from database.notifications import NotificationRepository
from database.repository import JobRepository
from database.session import create_db_engine, init_db, make_session_factory
from database.whatsapp import WhatsAppRepository

def _is_today_local(value) -> bool:
    """Return True when ``value`` falls on today's local calendar date."""
    if value is None:
        return False
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return False
        try:
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return False
    if not isinstance(value, datetime):
        return False
    if value.tzinfo is not None:
        try:
            value = value.astimezone().replace(tzinfo=None)
        except Exception:
            value = value.replace(tzinfo=None)
    return value.date() == datetime.now().date()


def _format_ampm(value) -> str:
    """Format a datetime-like value as '10:15 AM' (local time)."""
    if value is None:
        return "—"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "—"
        try:
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return text[:16]
    if not isinstance(value, datetime):
        return str(value)
    if value.tzinfo is not None:
        try:
            value = value.astimezone()
        except Exception:
            pass
    try:
        return value.strftime("%I:%M %p").lstrip("0")
    except Exception:
        return str(value)[:16]


# --------------------------------------------------------------------------- #
# Column labels shared by the UI, export and tests.
# --------------------------------------------------------------------------- #
JOB_COLUMNS = [
    "ID",
    "Title",
    "Company",
    "Location",
    "Remote",
    "Platform",
    "Category",
    "Employment Type",
    "Salary",
    "Match Score",
    "Match Rationale",
    "Skills",
    "Confidence",
    "Band",
    "Issues",
    "URL",
    "Apply Email",
    "Email Date",
    "Source Subject",
    "Sender",
    "Source",
    "Audience",
    "Collected At",
]

HISTORY_COLUMNS = [
    "ID",
    "Message ID",
    "Subject",
    "Sender",
    "Status",
    "Jobs",
    "Attempts",
    "Received",
    "Last Processed",
    "Error",
]

APPLICATION_COLUMNS = [
    "ID",
    "Date",
    "Company",
    "Job Title",
    "Recipient",
    "Status",
    "Engine",
    "CV",
    "Gmail Message ID",
    "Response",
    "Response Snippet",
    "Job URL",
    "Error",
]


def _skills_text(skills: list[str]) -> str | None:
    """Join a skill list into a single cell value (``None`` when empty)."""
    return ", ".join(skills) if skills else None


@dataclass
class DashboardMetrics:
    """The headline metrics shown on the dashboard overview.

    All values are derived from the database at call time.
    """

    total_jobs: int = 0
    linkedin_jobs: int = 0
    indeed_jobs: int = 0
    other_jobs: int = 0
    jobs_needing_review: int = 0
    successfully_processed_emails: int = 0
    total_emails: int = 0
    failed_emails: int = 0
    needs_review_emails: int = 0
    last_run_at: str | None = None
    average_confidence: float = 0.0
    platform_breakdown: dict[str, int] = field(default_factory=dict)
    status_breakdown: dict[str, int] = field(default_factory=dict)

    # --- v5 automation metrics ---
    today_jobs: int = 0
    total_applications: int = 0
    auto_applied: int = 0
    pending_approvals: int = 0
    manual_required: int = 0
    responses: int = 0
    whatsapp_groups: int = 0
    whatsapp_jobs: int = 0
    self_audience_jobs: int = 0
    other_audience_jobs: int = 0


class DashboardData:
    """Read-only view over the jobs + processing-history tables."""

    def __init__(
        self,
        session_factory: sessionmaker,
        *,
        min_confidence: float = 0.5,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = JobRepository(session_factory)
        self._history = EmailHistoryRepository(session_factory)
        self._applications = ApplicationRepository(session_factory)
        self._approvals = ApprovalRepository(session_factory)
        self._notifications = NotificationRepository(session_factory)
        self._whatsapp = WhatsAppRepository(session_factory)
        self._chat = ChatRepository(session_factory)
        self.min_confidence = min_confidence

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #
    @classmethod
    def from_settings(cls) -> "DashboardData":
        """Build a service bound to the configured database."""
        settings = get_settings()
        engine = create_db_engine(settings.resolved_database_url)
        init_db(engine)
        return cls(
            make_session_factory(engine),
            min_confidence=settings.min_confidence,
        )

    @classmethod
    def from_path(cls, db_path: str | Path, *, min_confidence: float = 0.5) -> "DashboardData":
        """Build a service for an explicit SQLite file (used by tests)."""
        engine = create_db_engine(f"sqlite:///{Path(db_path).as_posix()}")
        init_db(engine)
        return cls(make_session_factory(engine), min_confidence=min_confidence)

    # ------------------------------------------------------------------ #
    # Properties
    # ------------------------------------------------------------------ #
    @property
    def jobs_repository(self) -> JobRepository:
        return self._jobs

    @property
    def history_repository(self) -> EmailHistoryRepository:
        return self._history

    @property
    def applications_repository(self) -> ApplicationRepository:
        return self._applications

    @property
    def approvals_repository(self) -> ApprovalRepository:
        return self._approvals

    @property
    def notifications_repository(self) -> NotificationRepository:
        return self._notifications

    @property
    def whatsapp_repository(self) -> WhatsAppRepository:
        return self._whatsapp

    @property
    def chat_repository(self) -> ChatRepository:
        return self._chat

    @property
    def session_factory(self):
        """Expose the session factory for views that build their own services."""
        return self._session_factory

    # ------------------------------------------------------------------ #
    # Metrics
    # ------------------------------------------------------------------ #
    def metrics(self) -> DashboardMetrics:
        """Compute the dashboard headline metrics from the database."""
        platforms = self._jobs.platform_counts()
        statuses = self._history.status_counts()

        total_jobs = self._jobs.count()
        linkedin = platforms.get("LinkedIn", 0)
        indeed = platforms.get("Indeed", 0)

        jobs = self._jobs.all_jobs()
        confidences = [j.parsing_confidence for j in jobs if j.parsing_confidence is not None]
        average_confidence = round(sum(confidences) / len(confidences), 3) if confidences else 0.0

        audience_counts = self._jobs.audience_counts()
        threshold = float(get_settings().auto_apply_threshold or 80.0)
        pending = [
            request
            for request in self._approvals.list_pending(limit=1000)
            if is_review_candidate(request.match_score, request.reason, threshold)
        ]
        manual_required = len(self.manual_apply_jobs(limit=1000))
        whatsapp_groups = self._whatsapp.list_groups()

        return DashboardMetrics(
            total_jobs=total_jobs,
            linkedin_jobs=linkedin,
            indeed_jobs=indeed,
            other_jobs=max(total_jobs - linkedin - indeed, 0),
            jobs_needing_review=self._jobs.count_needing_review(self.min_confidence),
            successfully_processed_emails=statuses.get("success", 0),
            total_emails=self._history.count(),
            failed_emails=statuses.get("failed", 0),
            needs_review_emails=statuses.get("needs_review", 0),
            last_run_at=self._history.get_state("last_run_at"),
            average_confidence=average_confidence,
            platform_breakdown=platforms,
            status_breakdown=statuses,
            today_jobs=self._jobs.today_count(),
            total_applications=self._applications.sent_count(),
            auto_applied=self._applications.auto_sent_count(),
            pending_approvals=len(pending),
            manual_required=manual_required,
            responses=self._applications.response_count(),
            whatsapp_groups=len(whatsapp_groups),
            whatsapp_jobs=self._whatsapp.total_jobs_found(),
            self_audience_jobs=audience_counts.get("self", 0),
            other_audience_jobs=audience_counts.get("other", 0),
        )

    # ------------------------------------------------------------------ #
    # DataFrames
    # ------------------------------------------------------------------ #
    def jobs_dataframe(self, limit: int | None = None) -> pd.DataFrame:
        """Return every stored job as a labelled DataFrame."""
        rows = [self._job_row(job) for job in self._jobs.all_jobs(limit=limit)]
        return pd.DataFrame(rows, columns=JOB_COLUMNS)

    def search_jobs_dataframe(
        self,
        *,
        text: str | None = None,
        category: str | None = None,
        location: str | None = None,
        remote_only: bool = False,
        min_match_score: float | None = None,
        source: str | None = None,
        audience: str | None = None,
        location_mode: str | None = None,
        limit: int | None = None,
    ) -> pd.DataFrame:
        """Return jobs matching the given filters as a labelled DataFrame.

        Thin wrapper around :meth:`database.repository.JobRepository.search_jobs`
        so the Jobs/Search pages never build SQL themselves.
        """
        jobs = self._jobs.search_jobs(
            text=text,
            category=category,
            location=location,
            remote_only=remote_only,
            min_match_score=min_match_score,
            source=source,
            audience=audience,
            location_mode=location_mode,
            limit=limit,
        )
        rows = [self._job_row(job) for job in jobs]
        return pd.DataFrame(rows, columns=JOB_COLUMNS)

    def distinct_categories(self) -> list[str]:
        """Return the set of categories present in the store."""
        return self._jobs.distinct_categories()

    def distinct_sources(self) -> list[str]:
        """Return the set of discovery sources present in the store."""
        sources = {
            (job.discovery_source or "").strip()
            for job in self._jobs.all_jobs()
            if (job.discovery_source or "").strip()
        }
        return sorted(sources)

    def remote_count(self) -> int:
        """Return the number of jobs flagged as remote."""
        return self._jobs.remote_count()

    def matched_count(self) -> int:
        """Return the number of jobs carrying a CV match score."""
        return self._jobs.matched_count()

    def history_dataframe(self, limit: int | None = None) -> pd.DataFrame:
        """Return the processing history (newest first) as a DataFrame."""
        entries = self._history.list_recent(limit=limit or 10_000)
        rows = [self._history_row(entry) for entry in entries]
        return pd.DataFrame(rows, columns=HISTORY_COLUMNS)

    def applications_dataframe(self, limit: int | None = None) -> pd.DataFrame:
        """Return the application history (newest first) as a DataFrame."""
        entries = self._applications.list_recent(limit=limit or 10_000)
        rows = [self._application_row(entry) for entry in entries]
        return pd.DataFrame(rows, columns=APPLICATION_COLUMNS)

    def applied_job_ids(self) -> set[int]:
        """Return the job ids that already have a sent application."""
        return self._applications.applied_job_ids()

    # ------------------------------------------------------------------ #
    # v5: assistant / approval helpers
    # ------------------------------------------------------------------ #
    def latest_jobs(self, limit: int = 8) -> list[dict]:
        """Return the newest jobs as compact dictionaries for the assistant."""
        applied = self._applications.applied_job_ids()
        pending = {
            request.job_id: request.reason
            for request in self._approvals.list_pending(limit=1000)
        }
        rows: list[dict] = []
        for job in self._jobs.all_jobs(limit=limit):
            if job.id in applied:
                status = "applied"
            elif job.id in pending:
                status = "pending"
            else:
                status = "new"
            rows.append(
                {
                    "id": job.id,
                    "title": job.job_title,
                    "company": job.company_name,
                    "location": job.location,
                    "is_remote": bool(job.is_remote),
                    "salary": job.salary,
                    "employment_type": job.employment_type,
                    "match_score": job.match_score,
                    "match_rationale": job.match_rationale,
                    "url": job.job_url,
                    "email": job.application_email,
                    "source": job.discovery_source or job.source_platform,
                    "audience": job.audience or "self",
                    "created_at": job.created_at.isoformat() if job.created_at else None,
                    "status": status,
                }
            )
        return rows

    def pending_jobs(self, limit: int = 20) -> list[dict]:
        """Return *review-band* approvals (70-79 %) joined with job details.

        Rows below 70 % and 80 %+ jobs without an email are deliberately
        excluded: the former are ignored, the latter are surfaced by
        :meth:`manual_apply_jobs` instead.
        """
        threshold = float(get_settings().auto_apply_threshold or 80.0)
        rows: list[dict] = []
        for request in self._approvals.list_pending(limit=1000):
            if not is_review_candidate(request.match_score, request.reason, threshold):
                continue
            job = self._jobs.get_job(request.job_id) if request.job_id else None
            if job is not None:
                try:
                    from core.eligibility import eligibility_blockers

                    if eligibility_blockers(
                        title=job.job_title or "",
                        description=job.job_description or "",
                        skills=job.skills_list,
                        location=job.location or "",
                        company=job.company_name or "",
                    ):
                        continue
                except Exception:
                    pass
            rows.append(
                {
                    "request_id": request.id,
                    "job_id": request.job_id,
                    "title": getattr(job, "job_title", "") or "",
                    "company": getattr(job, "company_name", "") or "",
                    "location": getattr(job, "location", "") or "",
                    "is_remote": bool(getattr(job, "is_remote", False)),
                    "salary": getattr(job, "salary", "") or "",
                    "employment_type": getattr(job, "employment_type", "") or "",
                    "match_score": request.match_score,
                    "reason": request.reason,
                    "note": request.note or "",
                    "url": getattr(job, "job_url", "") or "",
                    "description": getattr(job, "job_description", "") or "",
                    "email": getattr(job, "application_email", "") or "",
                    "created_at": request.created_at,
                }
            )
            if len(rows) >= limit:
                break
        return rows


    def ready_jobs(self, limit: int = 30) -> list[dict]:
        """Return 80-100% jobs prepared and waiting for explicit approval."""
        from core.score_bands import is_ready_candidate

        threshold = float(get_settings().auto_apply_threshold or 80.0)
        rows: list[dict] = []
        for request in self._approvals.list_pending(limit=1000):
            if not is_ready_candidate(request.match_score, request.reason, threshold):
                continue
            job = self._jobs.get_job(request.job_id) if request.job_id else None
            if job is None:
                continue
            try:
                from core.eligibility import eligibility_blockers
                if eligibility_blockers(
                    title=job.job_title or "",
                    description=job.job_description or "",
                    skills=job.skills_list,
                    location=job.location or "",
                    company=job.company_name or "",
                ):
                    continue
            except Exception:
                pass
            rows.append(
                {
                    "request_id": request.id,
                    "job_id": request.job_id,
                    "title": getattr(job, "job_title", "") or "",
                    "company": getattr(job, "company_name", "") or "",
                    "location": getattr(job, "location", "") or "",
                    "is_remote": bool(getattr(job, "is_remote", False)),
                    "salary": getattr(job, "salary", "") or "",
                    "employment_type": getattr(job, "employment_type", "") or "",
                    "match_score": request.match_score,
                    "reason": request.reason,
                    "note": request.note or "",
                    "url": getattr(job, "job_url", "") or "",
                    "description": getattr(job, "job_description", "") or "",
                    "email": getattr(job, "application_email", "") or "",
                    "created_at": request.created_at,
                }
            )
        return rows[:limit]

    def manual_apply_jobs(self, limit: int = 30) -> list[dict]:
        """Return 80%+ jobs that have no email and are not applied/queued as ready."""
        threshold = float(get_settings().auto_apply_threshold or 80.0)
        applied = self._applications.applied_job_ids()
        pending_ids = {r.job_id for r in self._approvals.list_pending(limit=2000) if r.job_id}
        rows: list[dict] = []
        for job in self._jobs.all_jobs():
            if job.id in applied or job.id in pending_ids:
                continue
            if (job.audience or "self") != "self":
                continue
            if job.match_score is None or float(job.match_score) < threshold:
                continue
            if is_valid_email(job.application_email or ""):
                continue
            # Safety net: never show ineligible/non-job digests in manual queue.
            try:
                from core.eligibility import eligibility_blockers

                if eligibility_blockers(
                    title=job.job_title or "",
                    description=job.job_description or "",
                    skills=job.skills_list,
                    location=job.location or "",
                    company=job.company_name or "",
                ):
                    continue
            except Exception:
                pass
            rows.append(
                {
                    "job_id": job.id,
                    "title": job.job_title or "",
                    "company": job.company_name or "",
                    "location": job.location or "",
                    "is_remote": bool(job.is_remote),
                    "salary": job.salary or "",
                    "employment_type": job.employment_type or "",
                    "match_score": job.match_score,
                    "url": job.job_url or "",
                    "description": job.job_description or "",
                    "email": job.application_email or "",
                    "created_at": job.created_at,
                }
            )
            if len(rows) >= limit:
                break
        return rows

    def recent_applications(self, limit: int = 10) -> list[dict]:
        """Return recent applications with the job's match score (for chat)."""
        rows: list[dict] = []
        for entry in self._applications.list_recent(limit=limit):
            job = self._jobs.get_job(entry.job_id) if entry.job_id else None
            rows.append(
                {
                    "id": entry.id,
                    "job_id": entry.job_id,
                    "company": entry.company_name or getattr(job, "company_name", ""),
                    "title": entry.job_title or getattr(job, "job_title", ""),
                    "recipient": entry.recipient_email,
                    "status": entry.status,
                    "engine": entry.engine,
                    "score": getattr(job, "match_score", None),
                    "response": entry.response_status or "none",
                    "date": (entry.application_date or entry.created_at).isoformat()
                    if (entry.application_date or entry.created_at)
                    else None,
                }
            )
        return rows

    def recent_notifications(self, limit: int = 10) -> list[dict]:
        """Return recent notifications as dictionaries (for chat)."""
        return [
            {
                "id": note.id,
                "title": note.title,
                "description": note.description,
                "category": note.category,
                "timestamp": note.timestamp.isoformat() if note.timestamp else None,
                "is_read": bool(note.is_read),
            }
            for note in self._notifications.get_all(limit=limit)
        ]

    def recent_email_history(self, limit: int = 10) -> list[dict]:
        """Return recent processed-email rows as dictionaries (for chat)."""
        return [
            {
                "id": entry.id,
                "subject": entry.subject,
                "sender": entry.sender,
                "status": entry.status,
                "jobs": entry.job_count,
                "received": entry.received_at.isoformat() if entry.received_at else None,
                "processed": entry.last_processed_at.isoformat()
                if entry.last_processed_at
                else None,
                "error": entry.error,
            }
            for entry in self._history.list_recent(limit=limit)
        ]

    def clear_pending(self) -> tuple[int, int]:
        """Delete every pending approval and the job rows they point at.

        Returns ``(approvals_deleted, jobs_deleted)``. Used by the "Clear
        history" actions so a reset also removes the pending review queue.
        """
        pending = self._approvals.list_pending(limit=10000)
        job_ids = [request.job_id for request in pending if request.job_id]
        approvals_deleted = self._approvals.delete_for_jobs(job_ids) if job_ids else 0
        jobs_deleted = self._jobs.delete_jobs(job_ids) if job_ids else 0
        return approvals_deleted, jobs_deleted

    def repair_job_urls(self) -> int:
        """Backfill missing job URLs by extracting from description/text fields."""
        from core.url_utils import resolve_job_url
        from database.models import Job

        fixed = 0
        with self._sessions() as session:
            rows = session.query(Job).all()
            for row in rows:
                current = (row.job_url or "").strip()
                resolved = resolve_job_url(
                    url=current,
                    description=row.job_description or "",
                    source=row.email_subject or "",
                    title=row.job_title or "",
                    company=row.company_name or "",
                )
                if resolved and resolved != current:
                    row.job_url = resolved
                    fixed += 1
            if fixed:
                session.commit()
        return fixed

    def cleanup_low_match_and_stale(self, *, today_only: bool = True) -> dict:
        """Delete low-match/junk jobs and stale notifications.

        Removes:
        - jobs with match_score < 70 (including <=20 capped ineligible/digest items)
        - jobs older than today's local date when today_only cleanup is requested
        - stale old approval/review notifications (older than today)
        Keeps 70%+ active matches and Application History intact.
        """
        from datetime import datetime

        today = datetime.now().date()  # dynamic local date every run/day
        applied_ids = self._applications.applied_job_ids()
        jobs = self._jobs.all_jobs()
        delete_ids: list[int] = []

        for job in jobs:
            if job.id in applied_ids:
                continue
            score = job.match_score
            created = job.created_at
            created_date = None
            if isinstance(created, datetime):
                created_date = created.astimezone().date() if created.tzinfo else created.date()
            is_old = bool(today_only and created_date is not None and created_date < today)
            is_low = isinstance(score, (int, float)) and float(score) < 70
            is_unscored_old = (score is None and is_old)
            if is_low or is_old or is_unscored_old:
                delete_ids.append(int(job.id))

        approvals_deleted = self._approvals.delete_for_jobs(delete_ids) if delete_ids else 0
        jobs_deleted = self._jobs.move_to_trash(delete_ids) if delete_ids else 0
        stale_notifications = self._notifications.clear_stale(keep_today_local=True)
        return {
            "jobs_deleted": int(jobs_deleted),
            "approvals_deleted": int(approvals_deleted),
            "notifications_deleted": int(stale_notifications),
            "today": today.isoformat(),
        }

    def agent_context(self, monitor_status=None) -> dict:
        """Build the live statistics dictionary used by the NOVA assistant."""
        metrics = self.metrics()
        settings = get_settings()
        return {
            "monitoring_enabled": bool(getattr(monitor_status, "enabled", False)),
            "total_jobs": metrics.total_jobs,
            "today_jobs": metrics.today_jobs,
            "total_applications": metrics.total_applications,
            "auto_applied": metrics.auto_applied,
            "pending_approvals": metrics.pending_approvals,
            "manual_required": metrics.manual_required,
            "responses": metrics.responses,
            "whatsapp_groups": metrics.whatsapp_groups,
            "whatsapp_jobs": metrics.whatsapp_jobs,
            "threshold": float(settings.auto_apply_threshold or 80),
            "last_run": getattr(monitor_status, "last_run_at", None),
            "next_run": getattr(monitor_status, "next_run_at", None),
            "latest_jobs": self.latest_jobs(limit=15),
            "pending_jobs": self.pending_jobs(limit=15),
            "manual_jobs": self.manual_apply_jobs(limit=15),
            "applications": self.recent_applications(limit=15),
            "notifications": self.recent_notifications(limit=15),
            "email_history": self.recent_email_history(limit=15),
        }

    # ------------------------------------------------------------------ #
    # Filters / helpers
    # ------------------------------------------------------------------ #
    def distinct_platforms(self) -> list[str]:
        return sorted(self._jobs.platform_counts().keys())

    def distinct_employment_types(self) -> list[str]:
        values = {
            (job.employment_type or "").strip()
            for job in self._jobs.all_jobs()
            if (job.employment_type or "").strip()
        }
        return sorted(values)

    # ------------------------------------------------------------------ #
    # Row mappers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _job_row(job: Job) -> dict:
        confidence = job.parsing_confidence
        return {
            "ID": job.id,
            "Title": job.job_title,
            "Company": job.company_name,
            "Location": job.location,
            "Remote": bool(job.is_remote),
            "Platform": job.source_platform or "Unknown",
            "Category": job.job_category,
            "Employment Type": job.employment_type,
            "Salary": job.salary,
            "Match Score": job.match_score,
            "Match Rationale": job.match_rationale,
            "Skills": _skills_text(job.skills_list),
            "Confidence": confidence,
            "Band": confidence_band(confidence) if confidence is not None else "unknown",
            "Issues": ", ".join(job.validation_issue_list) or None,
            "URL": job.job_url,
            "Apply Email": job.application_email,
            "Email Date": job.email_date,
            "Source Subject": job.email_subject,
            "Sender": job.email_sender,
            "Source": job.discovery_source,
            "Audience": job.audience or "self",
            "Collected At": job.created_at,
        }

    @staticmethod
    def _application_row(entry: Application) -> dict:
        return {
            "ID": entry.id,
            "Date": entry.application_date or entry.created_at,
            "Company": entry.company_name,
            "Job Title": entry.job_title,
            "Recipient": entry.recipient_email,
            "Status": entry.status,
            "Engine": entry.engine,
            "CV": entry.cv_filename,
            "Gmail Message ID": entry.gmail_message_id,
            "Response": entry.response_status or "none",
            "Response Snippet": entry.response_snippet,
            "Job URL": entry.job_url,
            "Error": entry.error,
        }

    @staticmethod
    def _history_row(entry: ProcessedEmail) -> dict:
        return {
            "ID": entry.id,
            "Message ID": entry.gmail_message_id,
            "Subject": entry.subject,
            "Sender": entry.sender,
            "Status": entry.status,
            "Jobs": entry.job_count,
            "Attempts": entry.attempts,
            "Received": entry.received_at,
            "Last Processed": entry.last_processed_at,
            "Error": entry.error,
        }

    def timeline_events(self, limit: int = 30, *, today_only: bool = False) -> list[dict]:
        """Return a chronological (newest-first) feed of timestamped updates."""
        events: list[dict] = []
        applied_ids = self._applications.applied_job_ids()

        for job in self._jobs.all_jobs():
            when = job.created_at
            if today_only and not _is_today_local(when):
                continue
            score = job.match_score
            score_text = f"{float(score):.0f}% match" if isinstance(score, (int, float)) else "new"
            title = job.job_title or "Untitled role"
            company = job.company_name or "Unknown company"
            if isinstance(score, (int, float)) and float(score) >= 80 and job.id in applied_ids:
                action = "Auto-applied / applied via Gmail"
                icon = "✅"
            elif isinstance(score, (int, float)) and 70 <= float(score) < 80:
                action = "Waiting for Apply / Skip decision"
                icon = "🟡"
            elif isinstance(score, (int, float)) and float(score) < 70:
                action = "Ignored (below 70%)"
                icon = "⚪"
            else:
                action = "Found"
                icon = "🔎"
            events.append(
                {
                    "time": _format_ampm(when),
                    "when": when,
                    "text": f"{title} at {company} ({score_text}) -> {action}",
                    "icon": icon,
                }
            )

        for note in self._notifications.get_all(limit=limit):
            when = note.timestamp
            if today_only and not _is_today_local(when):
                continue
            events.append(
                {
                    "time": _format_ampm(when),
                    "when": when,
                    "text": note.description or note.title,
                    "icon": "🔔",
                }
            )

        def _key(item):
            when = item.get("when")
            if isinstance(when, datetime):
                return when
            return datetime.min

        events.sort(key=_key, reverse=True)
        return events[:limit]
