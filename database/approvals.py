"""Persistence for Confirm / Cancel approval requests (v5).

Every scored job that does **not** qualify for automatic application becomes a
pending approval request. The notification centre and the Auto-Apply page read
these rows and let the user approve or reject them with one click.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from database.models import ApprovalRequest, utcnow


class ApprovalRepository:
    """Data-access object for :class:`database.models.ApprovalRequest`."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    def get_or_create_pending(
        self,
        job_id: int,
        *,
        match_score: float | None,
        reason: str = "low_match",
        note: str = "",
    ) -> ApprovalRequest:
        """Return the existing pending request for ``job_id`` or create one."""
        with self._session_factory() as session:
            existing = session.scalars(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.job_id == job_id,
                    ApprovalRequest.status == "pending",
                )
                .order_by(ApprovalRequest.id.desc())
                .limit(1)
            ).first()
            if existing is not None:
                existing.match_score = match_score
                existing.reason = reason
                existing.note = note or existing.note
                session.commit()
                session.refresh(existing)
                return existing

            row = ApprovalRequest(
                job_id=job_id,
                match_score=match_score,
                status="pending",
                reason=reason,
                note=note or None,
                created_at=utcnow(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def get_pending_for_job(self, job_id: int) -> ApprovalRequest | None:
        with self._session_factory() as session:
            return session.scalars(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.job_id == job_id,
                    ApprovalRequest.status == "pending",
                )
                .order_by(ApprovalRequest.id.desc())
                .limit(1)
            ).first()

    def list_pending(self, limit: int = 100) -> list[ApprovalRequest]:
        with self._session_factory() as session:
            stmt = (
                select(ApprovalRequest)
                .where(ApprovalRequest.status == "pending")
                .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
                .limit(limit)
            )
            return list(session.scalars(stmt))

    def list_recent(self, limit: int = 100) -> list[ApprovalRequest]:
        with self._session_factory() as session:
            stmt = (
                select(ApprovalRequest)
                .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
                .limit(limit)
            )
            return list(session.scalars(stmt))

    def decide(self, request_id: int, status: str, *, decided_by: str = "user") -> None:
        """Mark a request approved / rejected."""
        with self._session_factory() as session:
            row = session.get(ApprovalRequest, request_id)
            if row is None:
                return
            row.status = status
            row.decided_at = utcnow()
            row.decided_by = decided_by
            session.commit()

    def decide_for_job(self, job_id: int, status: str, *, decided_by: str = "user") -> None:
        with self._session_factory() as session:
            rows = list(
                session.scalars(
                    select(ApprovalRequest).where(
                        ApprovalRequest.job_id == job_id,
                        ApprovalRequest.status == "pending",
                    )
                )
            )
            for row in rows:
                row.status = status
                row.decided_at = utcnow()
                row.decided_by = decided_by
            session.commit()

    def count_pending(self) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(ApprovalRequest)
                    .where(ApprovalRequest.status == "pending")
                )
                or 0
            )

    def status_counts(self) -> dict[str, int]:
        with self._session_factory() as session:
            stmt = select(ApprovalRequest.status, func.count()).group_by(ApprovalRequest.status)
            return {status: count for status, count in session.execute(stmt)}

    def clear(self) -> int:
        """Delete every approval request (pending and decided)."""
        with self._session_factory() as session:
            deleted = session.query(ApprovalRequest).delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)

    def clear_decided(self) -> int:
        """Delete only already-decided requests, keeping the pending inbox."""
        with self._session_factory() as session:
            deleted = (
                session.query(ApprovalRequest)
                .filter(ApprovalRequest.status != "pending")
                .delete(synchronize_session=False)
            )
            session.commit()
            return int(deleted or 0)

    def delete_for_jobs(self, job_ids: list[int]) -> int:
        """Delete every approval request that points at the given jobs."""
        ids = [int(job_id) for job_id in job_ids if job_id is not None]
        if not ids:
            return 0
        with self._session_factory() as session:
            deleted = (
                session.query(ApprovalRequest)
                .filter(ApprovalRequest.job_id.in_(ids))
                .delete(synchronize_session=False)
            )
            session.commit()
            return int(deleted or 0)
