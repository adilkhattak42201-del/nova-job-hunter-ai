"""Incremental-sync history and sync-state persistence.

``EmailHistoryRepository`` is the restart-safe memory of the collector:

* it records every Gmail message that was processed (with a status),
* it answers "have I already processed this message id?",
* it stores small key/value sync markers (last run time, last history id).

Because the records live in SQLite, a run can be interrupted and resumed
without re-processing emails that were already handled.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from core.status import ProcessingStatus
from database.models import ProcessedEmail, SyncState, utcnow

# Well-known sync-state keys.
STATE_LAST_RUN_AT = "last_run_at"
STATE_LAST_HISTORY_ID = "last_history_id"
STATE_LAST_MESSAGE_ID = "last_message_id"
STATE_TOTAL_PROCESSED = "total_processed"


@dataclass
class EmailMeta:
    """Minimal original-email metadata preserved for debugging/verification."""

    message_id: str
    thread_id: str = ""
    subject: str = ""
    sender: str = ""
    received_at: object | None = None  # datetime | None
    snippet: str = ""


class EmailHistoryRepository:
    """Data-access object for :class:`database.models.ProcessedEmail`."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #
    def is_processed(self, message_id: str) -> bool:
        """Return ``True`` when ``message_id`` already exists in the history."""
        if not message_id:
            return False
        with self._session_factory() as session:
            stmt = select(ProcessedEmail.id).where(
                ProcessedEmail.gmail_message_id == message_id
            )
            return session.scalars(stmt).first() is not None

    def processed_message_ids(self) -> set[str]:
        """Return the set of every message id already processed."""
        with self._session_factory() as session:
            return {
                row[0]
                for row in session.execute(
                    select(ProcessedEmail.gmail_message_id)
                )
            }

    def filter_new(self, message_ids: list[str]) -> list[str]:
        """Return only the ids that have not been processed yet (order preserved)."""
        done = self.processed_message_ids()
        return [message_id for message_id in message_ids if message_id not in done]

    def get(self, message_id: str) -> ProcessedEmail | None:
        with self._session_factory() as session:
            stmt = select(ProcessedEmail).where(
                ProcessedEmail.gmail_message_id == message_id
            )
            return session.scalars(stmt).first()

    def list_recent(self, limit: int = 20) -> list[ProcessedEmail]:
        with self._session_factory() as session:
            stmt = (
                select(ProcessedEmail)
                .order_by(ProcessedEmail.last_processed_at.desc(), ProcessedEmail.id.desc())
                .limit(limit)
            )
            return list(session.scalars(stmt))

    def status_counts(self) -> dict[str, int]:
        with self._session_factory() as session:
            stmt = select(ProcessedEmail.status, func.count()).group_by(ProcessedEmail.status)
            return {status: count for status, count in session.execute(stmt)}

    def count(self) -> int:
        with self._session_factory() as session:
            return int(session.scalar(select(func.count()).select_from(ProcessedEmail)) or 0)

    def clear(self) -> int:
        """Delete every processed-email history row (sync markers are kept).

        Keeping the sync markers means the next Gmail run does not re-download
        the entire mailbox; only the visible history table is emptied.
        """
        with self._session_factory() as session:
            deleted = session.query(ProcessedEmail).delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)

    # ------------------------------------------------------------------ #
    # Writing
    # ------------------------------------------------------------------ #
    def record(
        self,
        message_id: str,
        status: str,
        *,
        meta: EmailMeta | None = None,
        job_count: int = 0,
        error: str | None = None,
    ) -> ProcessedEmail:
        """Insert or update the history row for ``message_id``.

        Re-recording the same message increments ``attempts`` - this keeps a
        useful audit trail if a failed email is retried later.
        """
        if not ProcessingStatus.is_valid(status):
            status = ProcessingStatus.NEEDS_REVIEW

        with self._session_factory() as session:
            existing = session.scalars(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == message_id)
            ).first()

            if existing is None:
                row = ProcessedEmail(
                    gmail_message_id=message_id,
                    thread_id=(meta.thread_id if meta else "") or None,
                    subject=(meta.subject if meta else "") or None,
                    sender=(meta.sender if meta else "") or None,
                    received_at=(meta.received_at if meta else None),
                    snippet=(meta.snippet if meta else "") or None,
                    status=status,
                    job_count=job_count,
                    attempts=1,
                    error=error,
                    first_processed_at=utcnow(),
                    last_processed_at=utcnow(),
                )
                session.add(row)
                try:
                    session.commit()
                except IntegrityError:
                    # Concurrent insert - fall back to updating.
                    session.rollback()
                    return self.record(message_id, status, meta=meta, job_count=job_count, error=error)
                session.refresh(row)
                return row

            existing.status = status
            existing.job_count = job_count
            existing.error = error
            existing.attempts = (existing.attempts or 0) + 1
            existing.last_processed_at = utcnow()
            if meta is not None:
                existing.thread_id = meta.thread_id or existing.thread_id
                existing.subject = meta.subject or existing.subject
                existing.sender = meta.sender or existing.sender
                existing.received_at = meta.received_at or existing.received_at
                existing.snippet = meta.snippet or existing.snippet
            session.commit()
            session.refresh(existing)
            return existing

    # ------------------------------------------------------------------ #
    # Sync state (restart safety)
    # ------------------------------------------------------------------ #
    def get_state(self, key: str, default: str | None = None) -> str | None:
        with self._session_factory() as session:
            row = session.get(SyncState, key)
            return row.value if row is not None else default

    def set_state(self, key: str, value: str) -> None:
        with self._session_factory() as session:
            row = session.get(SyncState, key)
            if row is None:
                session.add(SyncState(key=key, value=value))
            else:
                row.value = value
                row.updated_at = utcnow()
            session.commit()

    def all_state(self) -> dict[str, str | None]:
        with self._session_factory() as session:
            return {row.key: row.value for row in session.scalars(select(SyncState))}
