"""Repository layer: persists parsed jobs and enforces duplicate detection."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from core.models import ParsedJob
from core.normalizer import DedupKeys, compute_dedup_keys
from database.models import Job, utcnow


def _null_if_empty(value: str | None) -> str | None:
    """Return ``None`` for empty/whitespace strings so missing data stores as NULL."""
    text = (value or "").strip()
    return text or None


@dataclass
class SaveResult:
    """Outcome of persisting a single job."""

    saved: bool
    job_id: int | None = None
    job_title: str = ""
    company_name: str = ""
    reason: str = "created"  # "created" | "duplicate" | "skipped"
    matched_on: str = ""  # "url" | "company+title" when a duplicate


@dataclass
class BatchSummary:
    """Aggregate result of persisting many jobs."""

    total: int = 0
    created: int = 0
    duplicates: int = 0
    skipped: int = 0
    saved_job_ids: list[int] = field(default_factory=list)

    def register(self, result: SaveResult) -> None:
        self.total += 1
        if result.saved:
            self.created += 1
            if result.job_id is not None:
                self.saved_job_ids.append(result.job_id)
        elif result.reason == "duplicate":
            self.duplicates += 1
        else:
            self.skipped += 1


class JobRepository:
    """Data-access object for :class:`database.models.Job`."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    # ------------------------------------------------------------------ #
    # Writing
    # ------------------------------------------------------------------ #
    def save_job(self, job: ParsedJob) -> SaveResult:
        """Persist a job unless an equivalent one already exists."""
        if not job.is_meaningful():
            return SaveResult(saved=False, reason="skipped", job_title=job.job_title)

        keys = compute_dedup_keys(
            job_url=job.job_url,
            company_name=job.company_name,
            job_title=job.job_title,
            location=job.location,
        )

        with self._session_factory() as session:
            if keys.dedup_url or keys.dedup_ctl:
                existing = self._find_existing(session, keys)
                if existing is not None:
                    matched = (
                        "url"
                        if keys.dedup_url and existing.dedup_url == keys.dedup_url
                        else "company+title"
                    )
                    return SaveResult(
                        saved=False,
                        job_id=existing.id,
                        job_title=job.job_title,
                        company_name=job.company_name,
                        reason="duplicate",
                        matched_on=matched,
                    )

            row = self._to_row(job, keys)
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                # Race on the unique index - treat as duplicate.
                session.rollback()
                return SaveResult(
                    saved=False,
                    job_title=job.job_title,
                    company_name=job.company_name,
                    reason="duplicate",
                    matched_on="unique-constraint",
                )
            session.refresh(row)
            return SaveResult(
                saved=True,
                job_id=row.id,
                job_title=job.job_title,
                company_name=job.company_name,
                reason="created",
            )

    def save_many(self, jobs: list[ParsedJob]) -> BatchSummary:
        """Persist a collection of jobs and return aggregate statistics."""
        summary = BatchSummary()
        for job in jobs:
            summary.register(self.save_job(job))
        return summary

    # ------------------------------------------------------------------ #
    # Reading
    # ------------------------------------------------------------------ #
    def count(self, *, include_deleted: bool = False) -> int:
        with self._session_factory() as session:
            stmt = select(func.count()).select_from(Job)
            if not include_deleted:
                stmt = stmt.where(Job.is_deleted == False)  # noqa: E712
            return int(session.scalar(stmt) or 0)

    def all_jobs(self, limit: int | None = None, *, include_deleted: bool = False) -> list[Job]:
        with self._session_factory() as session:
            stmt = select(Job).order_by(Job.created_at.desc(), Job.id.desc())
            if not include_deleted:
                stmt = stmt.where(Job.is_deleted == False)  # noqa: E712
            if limit is not None:
                stmt = stmt.limit(limit)
            return list(session.scalars(stmt))

    def trash_jobs(self, limit: int | None = None) -> list[Job]:
        with self._session_factory() as session:
            stmt = select(Job).where(Job.is_deleted == True).order_by(Job.deleted_at.desc(), Job.id.desc())  # noqa: E712
            if limit is not None:
                stmt = stmt.limit(limit)
            return list(session.scalars(stmt))

    def platform_counts(self) -> dict[str, int]:
        with self._session_factory() as session:
            stmt = select(Job.source_platform, func.count()).group_by(Job.source_platform)
            return {platform or "Unknown": count for platform, count in session.execute(stmt)}

    def count_needing_review(self, min_confidence: float) -> int:
        """Count jobs that a human should review.

        A job needs review when its parsing confidence is below
        ``min_confidence`` or when validation recorded at least one issue.
        """
        with self._session_factory() as session:
            stmt = select(func.count()).select_from(Job).where(
                or_(
                    Job.parsing_confidence < min_confidence,
                    Job.validation_issues.is_not(None),
                )
            )
            return int(session.scalar(stmt) or 0)

    def get_job(self, job_id: int) -> Job | None:
        """Return a single job by primary key, or ``None``."""
        with self._session_factory() as session:
            return session.get(Job, job_id)

    # ------------------------------------------------------------------ #
    # Milestone 3: discovery / CV-match queries
    # ------------------------------------------------------------------ #
    def search_jobs(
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
    ) -> list[Job]:
        """Return jobs matching the given filters (newest first).

        Every filter is optional; ``None``/empty values are ignored. Location
        matching is a case-insensitive substring test so "Karachi" matches
        "Karachi, Pakistan".

        ``location_mode="pakistan_remote"`` applies the strict v5 rule used by
        the dashboard: keep Karachi / Pakistan jobs plus remote roles and hide
        foreign on-site postings.
        """
        conditions = []
        if text:
            needle = f"%{text.strip()}%"
            conditions.append(
                or_(
                    Job.job_title.ilike(needle),
                    Job.company_name.ilike(needle),
                    Job.location.ilike(needle),
                    Job.required_skills.ilike(needle),
                    Job.job_description.ilike(needle),
                )
            )
        if category:
            conditions.append(Job.job_category == category)
        if location:
            conditions.append(Job.location.ilike(f"%{location.strip()}%"))
        if remote_only:
            conditions.append(Job.is_remote.is_(True))
        if min_match_score is not None:
            conditions.append(Job.match_score >= min_match_score)
        if source:
            conditions.append(Job.discovery_source == source)
        if audience:
            conditions.append(Job.audience == audience)
        if location_mode == "pakistan_remote":
            conditions.append(
                or_(
                    Job.is_remote.is_(True),
                    Job.location.ilike("%karachi%"),
                    Job.location.ilike("%pakistan%"),
                    Job.location.is_(None),
                    Job.location == "",
                )
            )

        with self._session_factory() as session:
            stmt = select(Job)
            if conditions:
                stmt = stmt.where(*conditions)
            stmt = stmt.order_by(Job.created_at.desc(), Job.id.desc())
            if limit is not None:
                stmt = stmt.limit(limit)
            return list(session.scalars(stmt))

    def distinct_categories(self) -> list[str]:
        """Return the sorted set of non-empty job categories."""
        with self._session_factory() as session:
            stmt = select(Job.job_category).where(Job.job_category.is_not(None)).distinct()
            return sorted({value for value in session.scalars(stmt) if value})

    def category_counts(self) -> dict[str, int]:
        """Return ``{category: count}`` for stored jobs."""
        with self._session_factory() as session:
            stmt = (
                select(Job.job_category, func.count())
                .where(Job.job_category.is_not(None))
                .group_by(Job.job_category)
            )
            return {category: count for category, count in session.execute(stmt) if category}

    def remote_count(self) -> int:
        """Return the number of jobs flagged as remote."""
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count()).select_from(Job).where(Job.is_remote.is_(True))
                )
                or 0
            )

    def matched_count(self) -> int:
        """Return the number of jobs that carry a CV match score."""
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count()).select_from(Job).where(Job.match_score.is_not(None))
                )
                or 0
            )

    def average_match_score(self) -> float:
        """Return the mean CV match score across scored jobs (0.0 when none)."""
        with self._session_factory() as session:
            value = session.scalar(select(func.avg(Job.match_score)))
            return round(float(value), 3) if value is not None else 0.0

    # ------------------------------------------------------------------ #
    # v5: automation helpers
    # ------------------------------------------------------------------ #
    def jobs_by_ids(self, job_ids: list[int]) -> list[Job]:
        """Return the jobs with the given ids (order not guaranteed)."""
        if not job_ids:
            return []
        with self._session_factory() as session:
            stmt = select(Job).where(Job.id.in_(job_ids))
            return list(session.scalars(stmt))

    def unscored_jobs(self, limit: int = 100) -> list[Job]:
        """Return jobs that do not have a CV match score yet."""
        with self._session_factory() as session:
            stmt = (
                select(Job)
                .where(Job.match_score.is_(None))
                .order_by(Job.created_at.desc(), Job.id.desc())
                .limit(limit)
            )
            return list(session.scalars(stmt))

    def update_match_score(self, job_id: int, score: float | None, rationale: str = "") -> None:
        """Persist a freshly computed CV match score for one job."""
        with self._session_factory() as session:
            row = session.get(Job, job_id)
            if row is None:
                return
            row.match_score = score
            row.match_rationale = (rationale or "").strip() or None
            session.commit()

    def count_since(self, since) -> int:
        """Return the number of jobs collected at or after ``since``."""
        with self._session_factory() as session:
            stmt = select(func.count()).select_from(Job).where(Job.created_at >= since)
            return int(session.scalar(stmt) or 0)

    def today_count(self) -> int:
        """Return jobs whose verified publication date is today (Asia/Karachi)."""
        from core.time_utils import today_pk, to_pk_date

        today = today_pk()
        count = 0
        with self._session_factory() as session:
            rows = session.execute(select(Job.email_date)).scalars().all()
        for value in rows:
            if to_pk_date(value) == today:
                count += 1
        return count

    def audience_counts(self) -> dict[str, int]:
        """Return ``{audience: count}`` for stored jobs."""
        with self._session_factory() as session:
            stmt = select(Job.audience, func.count()).group_by(Job.audience)
            return {(audience or "self"): count for audience, count in session.execute(stmt)}

    def distinct_audiences(self) -> list[str]:
        """Return the sorted set of non-empty audiences."""
        with self._session_factory() as session:
            stmt = select(Job.audience).distinct()
            return sorted({value for value in session.scalars(stmt) if value})

    # ------------------------------------------------------------------ #
    # v5: deletion / cleanup
    # ------------------------------------------------------------------ #
    def delete_job(self, job_id: int) -> bool:
        """Delete a single job. Returns ``True`` when a row was removed."""
        return self.delete_jobs([job_id]) > 0

    def delete_jobs(self, job_ids: list[int]) -> int:
        """Delete the given jobs and return how many rows were removed."""
        ids = [int(job_id) for job_id in job_ids if job_id is not None]
        if not ids:
            return 0
        with self._session_factory() as session:
            deleted = (
                session.query(Job)
                .filter(Job.id.in_(ids))
                .delete(synchronize_session=False)
            )
            session.commit()
            return int(deleted or 0)

    def move_to_trash(self, job_ids: list[int]) -> int:
        ids = [int(job_id) for job_id in job_ids if job_id is not None]
        if not ids:
            return 0
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            rows = session.query(Job).filter(Job.id.in_(ids), Job.is_deleted == False).all()  # noqa: E712
            for row in rows:
                row.is_deleted = True
                row.deleted_at = now
            session.commit()
            return len(rows)

    def restore_from_trash(self, job_ids: list[int]) -> int:
        ids = [int(job_id) for job_id in job_ids if job_id is not None]
        if not ids:
            return 0
        with self._session_factory() as session:
            rows = session.query(Job).filter(Job.id.in_(ids), Job.is_deleted == True).all()  # noqa: E712
            for row in rows:
                row.is_deleted = False
                row.deleted_at = None
            session.commit()
            return len(rows)

    def clear_trash(self) -> int:
        with self._session_factory() as session:
            deleted = session.query(Job).filter(Job.is_deleted == True).delete(synchronize_session=False)  # noqa: E712
            session.commit()
            return int(deleted or 0)

    def move_all_active_to_trash(self, *, audience: str | None = None) -> int:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            query = session.query(Job).filter(Job.is_deleted == False)  # noqa: E712
            if audience:
                query = query.filter(Job.audience == audience)
            rows = query.all()
            for row in rows:
                row.is_deleted = True
                row.deleted_at = now
            session.commit()
            return len(rows)

    def clear_jobs(self, *, audience: str | None = None) -> int:
        """Delete every job (optionally only one audience). Returns rows removed."""
        with self._session_factory() as session:
            query = session.query(Job)
            if audience:
                query = query.filter(Job.audience == audience)
            deleted = query.delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _find_existing(session, keys: DedupKeys) -> Job | None:
        conditions = []
        if keys.dedup_url:
            conditions.append(Job.dedup_url == keys.dedup_url)
        if keys.dedup_ctl:
            conditions.append(Job.dedup_ctl == keys.dedup_ctl)
        if not conditions:
            return None
        stmt = select(Job).where(or_(*conditions)).limit(1)
        return session.scalars(stmt).first()

    @staticmethod
    def _to_row(job: ParsedJob, keys: DedupKeys) -> Job:
        skills_json = json.dumps(job.required_skills, ensure_ascii=False) if job.required_skills else None
        issues_json = json.dumps(job.validation_issues, ensure_ascii=False) if job.validation_issues else None
        return Job(
            job_title=_null_if_empty(job.job_title),
            company_name=_null_if_empty(job.company_name),
            location=_null_if_empty(job.location),
            job_description=_null_if_empty(job.job_description),
            job_url=_null_if_empty(job.job_url),
            application_email=_null_if_empty(job.application_email),
            required_skills=skills_json,
            salary=_null_if_empty(job.salary),
            employment_type=_null_if_empty(job.employment_type),
            source_platform=job.source_platform or "Unknown",
            email_date=job.email_date,
            published_at=getattr(job, "published_at", None) or job.email_date,
            date_verified=bool(getattr(job, "published_at", None) or job.email_date),
            gmail_message_id=job.gmail_message_id,
            gmail_thread_id=_null_if_empty(job.gmail_thread_id),
            email_subject=_null_if_empty(job.email_subject),
            email_sender=_null_if_empty(job.email_sender),
            parsing_confidence=job.parsing_confidence or None,
            validation_issues=issues_json,
            job_category=_null_if_empty(job.job_category),
            is_remote=bool(job.is_remote),
            match_score=job.match_score,
            match_rationale=_null_if_empty(job.match_rationale),
            discovery_source=_null_if_empty(job.discovery_source),
            audience=(job.audience or "self"),
            normalized_url=keys.normalized_url,
            normalized_company=keys.normalized_company,
            normalized_title=keys.normalized_title,
            normalized_location=keys.normalized_location,
            dedup_url=keys.dedup_url,
            dedup_ctl=keys.dedup_ctl,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
