"""Persistence for job applications (Milestone 4).

``ApplicationRepository`` records every application send attempt so the
sending status, Gmail message id and recipient are always auditable, and it
answers "have I already applied to this job?" so duplicates are prevented.

Only values that were already validated by :mod:`core.applications` reach this
layer - the repository never invents a recipient or a job detail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from core.status import ApplicationStatus
from database.models import Application, utcnow


@dataclass
class ApplicationRecord:
    """Input payload for persisting one application attempt."""

    recipient_email: str
    job_id: int | None = None
    job_title: str = ""
    company_name: str = ""
    job_url: str = ""
    subject: str = ""
    body: str = ""
    cover_letter: str = ""
    cv_filename: str = ""
    github_url: str = ""
    linkedin_url: str = ""
    gmail_message_id: str = ""
    gmail_thread_id: str = ""
    status: str = ApplicationStatus.SENT
    engine: str = "template"
    error: str | None = None
    application_date: datetime | None = None
    extra: dict = field(default_factory=dict)


def _null_if_empty(value: str | None) -> str | None:
    text = (value or "").strip()
    return text or None


class ApplicationRepository:
    """Data-access object for :class:`database.models.Application`."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    # ------------------------------------------------------------------ #
    # Writing
    # ------------------------------------------------------------------ #
    def save(self, record: ApplicationRecord) -> Application:
        """Persist one application attempt and return the stored row."""
        status = record.status if ApplicationStatus.is_valid(record.status) else ApplicationStatus.FAILED
        with self._session_factory() as session:
            row = Application(
                job_id=record.job_id,
                job_title=_null_if_empty(record.job_title),
                company_name=_null_if_empty(record.company_name),
                job_url=_null_if_empty(record.job_url),
                recipient_email=record.recipient_email.strip(),
                subject=_null_if_empty(record.subject),
                body=_null_if_empty(record.body),
                cover_letter=_null_if_empty(record.cover_letter),
                cv_filename=_null_if_empty(record.cv_filename),
                github_url=_null_if_empty(record.github_url),
                linkedin_url=_null_if_empty(record.linkedin_url),
                gmail_message_id=_null_if_empty(record.gmail_message_id),
                gmail_thread_id=_null_if_empty(record.gmail_thread_id),
                status=status,
                engine=record.engine or "template",
                error=_null_if_empty(record.error),
                application_date=record.application_date or (
                    utcnow() if status in ApplicationStatus.SENT_VALUES else None
                ),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    # ------------------------------------------------------------------ #
    # Duplicate prevention
    # ------------------------------------------------------------------ #
    def has_sent_for_job(self, job_id: int | None) -> bool:
        """Return ``True`` when a *sent* application already exists for ``job_id``."""
        if job_id is None:
            return False
        with self._session_factory() as session:
            stmt = select(Application.id).where(
                Application.job_id == job_id,
                Application.status.in_(ApplicationStatus.SENT_VALUES),
            )
            return session.scalars(stmt).first() is not None

    def find_sent_for_job(self, job_id: int | None) -> Application | None:
        """Return the most recent *sent* application for ``job_id`` (or ``None``)."""
        if job_id is None:
            return None
        with self._session_factory() as session:
            stmt = (
                select(Application)
                .where(
                    Application.job_id == job_id,
                    Application.status.in_(ApplicationStatus.SENT_VALUES),
                )
                .order_by(Application.application_date.desc(), Application.id.desc())
                .limit(1)
            )
            return session.scalars(stmt).first()

    # ------------------------------------------------------------------ #
    # Reading
    # ------------------------------------------------------------------ #
    def get(self, application_id: int) -> Application | None:
        with self._session_factory() as session:
            return session.get(Application, application_id)

    def list_recent(self, limit: int = 100) -> list[Application]:
        with self._session_factory() as session:
            stmt = (
                select(Application)
                .order_by(Application.created_at.desc(), Application.id.desc())
                .limit(limit)
            )
            return list(session.scalars(stmt))

    def list_for_job(self, job_id: int) -> list[Application]:
        with self._session_factory() as session:
            stmt = (
                select(Application)
                .where(Application.job_id == job_id)
                .order_by(Application.created_at.desc(), Application.id.desc())
            )
            return list(session.scalars(stmt))

    def status_counts(self) -> dict[str, int]:
        with self._session_factory() as session:
            stmt = select(Application.status, func.count()).group_by(Application.status)
            return {status: count for status, count in session.execute(stmt)}

    def count(self) -> int:
        with self._session_factory() as session:
            return int(session.scalar(select(func.count()).select_from(Application)) or 0)

    def sent_count(self) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(Application)
                    .where(Application.status.in_(ApplicationStatus.SENT_VALUES))
                )
                or 0
            )

    def auto_sent_count(self) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(Application)
                    .where(Application.status == ApplicationStatus.AUTO_SENT)
                )
                or 0
            )

    def applied_job_ids(self) -> set[int]:
        """Return the set of job ids that have at least one sent application."""
        with self._session_factory() as session:
            stmt = select(Application.job_id).where(
                Application.status.in_(ApplicationStatus.SENT_VALUES),
                Application.job_id.is_not(None),
            )
            return {job_id for job_id in session.scalars(stmt) if job_id is not None}

    # ------------------------------------------------------------------ #
    # v5: response tracking
    # ------------------------------------------------------------------ #
    def sent_with_threads(self, limit: int = 100) -> list[Application]:
        """Return sent applications that carry a Gmail thread id."""
        with self._session_factory() as session:
            stmt = (
                select(Application)
                .where(
                    Application.status.in_(ApplicationStatus.SENT_VALUES),
                    Application.gmail_thread_id.is_not(None),
                    Application.gmail_thread_id != "",
                )
                .order_by(Application.application_date.desc(), Application.id.desc())
                .limit(limit)
            )
            return list(session.scalars(stmt))

    def update_response(
        self,
        application_id: int,
        *,
        status: str,
        snippet: str = "",
        response_at: datetime | None = None,
    ) -> None:
        with self._session_factory() as session:
            row = session.get(Application, application_id)
            if row is None:
                return
            row.response_status = status
            row.response_snippet = (snippet or "").strip() or None
            row.response_at = response_at or utcnow()
            session.commit()

    def response_count(self) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(Application)
                    .where(Application.response_status == "replied")
                )
                or 0
            )

    # ------------------------------------------------------------------ #
    # v5: cleanup
    # ------------------------------------------------------------------ #
    def delete(self, application_id: int) -> bool:
        """Delete one application history row."""
        with self._session_factory() as session:
            deleted = (
                session.query(Application)
                .filter(Application.id == application_id)
                .delete(synchronize_session=False)
            )
            session.commit()
            return bool(deleted)

    def clear(self) -> int:
        """Delete every application history row. Returns rows removed.

        This only clears the local audit table; it does not recall emails that
        were already delivered to employers.
        """
        with self._session_factory() as session:
            deleted = session.query(Application).delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)
