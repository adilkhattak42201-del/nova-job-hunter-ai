"""SQLAlchemy ORM models for NOVA Job Hunter AI.

Three tables back Milestone 1:

* ``jobs``             - one row per unique job posting.
* ``processed_emails`` - the incremental sync / processing history.
* ``sync_state``       - small key/value store for restart-safe sync state.

Duplicate detection is backed by two nullable, unique columns on ``jobs``:

* ``dedup_url`` - a canonicalised job URL (primary identity).
* ``dedup_ctl`` - a "company | title | location" fingerprint (secondary identity).

Optional job fields are stored as ``NULL`` when the information was unavailable
in the source email - values are never invented.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from core.status import ApplicationStatus, ProcessingStatus


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def utcnow() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class Job(Base):
    """A single job posting extracted from a job-alert email."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # --- Core job fields (NULL when the email did not provide them) ---
    job_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    location: Mapped[str | None] = mapped_column(String(512), nullable=True)
    job_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    application_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    required_skills: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list or NULL
    salary: Mapped[str | None] = mapped_column(String(255), nullable=True)
    employment_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_platform: Mapped[str] = mapped_column(String(32), default="")
    email_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # --- Provenance (original email metadata for debugging / verification) ---
    gmail_message_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    gmail_thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email_subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    email_sender: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # --- Quality signals ---
    parsing_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    validation_issues: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list

    # --- Milestone 3: discovery + CV match scoring (all nullable) ---
    job_category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    is_remote: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    match_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovery_source: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # --- v5: who the job was searched for ("self" = Adil, "other" = someone else) ---
    audience: Mapped[str] = mapped_column(String(16), default="self", nullable=False, index=True)

    # --- Trash / lifecycle (recoverable, never silent delete) ---
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # --- Normalised fields for duplicate detection ---
    normalized_url: Mapped[str] = mapped_column(Text, default="")
    normalized_company: Mapped[str] = mapped_column(String(512), default="")
    normalized_title: Mapped[str] = mapped_column(String(512), default="")
    normalized_location: Mapped[str] = mapped_column(String(512), default="")
    dedup_url: Mapped[str | None] = mapped_column(String(1024), unique=True, nullable=True, index=True)
    dedup_ctl: Mapped[str | None] = mapped_column(String(1024), unique=True, nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    @property
    def skills_list(self) -> list[str]:
        """Return ``required_skills`` decoded into a Python list."""
        try:
            value = json.loads(self.required_skills or "[]")
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    @property
    def validation_issue_list(self) -> list[str]:
        """Return ``validation_issues`` decoded into a Python list."""
        try:
            value = json.loads(self.validation_issues or "[]")
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    def to_dict(self) -> dict[str, Any]:
        """Serialise the job to a JSON-friendly dictionary."""
        return {
            "id": self.id,
            "job_title": self.job_title,
            "company_name": self.company_name,
            "location": self.location,
            "job_url": self.job_url,
            "application_email": self.application_email,
            "required_skills": self.skills_list,
            "salary": self.salary,
            "employment_type": self.employment_type,
            "source_platform": self.source_platform,
            "email_date": self.email_date.isoformat() if self.email_date else None,
            "job_description": self.job_description,
            "gmail_message_id": self.gmail_message_id,
            "gmail_thread_id": self.gmail_thread_id,
            "email_subject": self.email_subject,
            "email_sender": self.email_sender,
            "parsing_confidence": self.parsing_confidence,
            "validation_issues": self.validation_issue_list,
            "job_category": self.job_category,
            "is_remote": bool(self.is_remote),
            "match_score": self.match_score,
            "match_rationale": self.match_rationale,
            "discovery_source": self.discovery_source,
            "audience": self.audience,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return (
            f"<Job id={self.id} title={self.job_title!r} company={self.company_name!r} "
            f"platform={self.source_platform!r}>"
        )


class ProcessedEmail(Base):
    """Incremental-sync history: exactly one row per Gmail message processed.

    The unique ``gmail_message_id`` guarantees an email is never processed twice
    and lets the system resume safely after a shutdown.
    """

    __tablename__ = "processed_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gmail_message_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Original email metadata (debugging / verification).
    subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sender: Mapped[str | None] = mapped_column(String(512), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snippet: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Processing outcome.
    status: Mapped[str] = mapped_column(String(20), default=ProcessingStatus.SUCCESS, index=True)
    job_count: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    first_processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return (
            f"<ProcessedEmail id={self.id} message={self.gmail_message_id!r} "
            f"status={self.status!r} jobs={self.job_count}>"
        )


class SyncState(Base):
    """Key/value store for restart-safe sync bookkeeping."""

    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Application(Base):
    """A job application submitted (or attempted) through the Gmail API.

    One row is written per send attempt so the sending status is always
    auditable. A *snapshot* of the job details is stored alongside the foreign
    key so the history page stays readable even if the job row is later changed.

    The recipient is only ever a value that was already present in the stored
    job data - it is validated before use and never invented.
    """

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Link back to the source job (nullable - kept as a snapshot if it vanishes).
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    # --- Job details snapshot ---
    job_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    job_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Recipient + message ---
    recipient_email: Mapped[str] = mapped_column(String(320), index=True)
    subject: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_letter: Mapped[str | None] = mapped_column(Text, nullable=True)
    # --- Attachments / profile links ---
    cv_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    github_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Gmail result ---
    gmail_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    gmail_thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # --- Outcome ---
    status: Mapped[str] = mapped_column(
        String(20), default=ApplicationStatus.SENT, index=True
    )
    engine: Mapped[str] = mapped_column(String(20), default='template')
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- v5: reply / response tracking ---
    response_status: Mapped[str] = mapped_column(String(20), default="none", index=True)
    response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    response_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)

    application_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'job_id': self.job_id,
            'job_title': self.job_title,
            'company_name': self.company_name,
            'job_url': self.job_url,
            'recipient_email': self.recipient_email,
            'subject': self.subject,
            'body': self.body,
            'cover_letter': self.cover_letter,
            'cv_filename': self.cv_filename,
            'github_url': self.github_url,
            'linkedin_url': self.linkedin_url,
            'gmail_message_id': self.gmail_message_id,
            'gmail_thread_id': self.gmail_thread_id,
            'status': self.status,
            'engine': self.engine,
            'error': self.error,
            'response_status': self.response_status,
            'response_at': self.response_at.isoformat() if self.response_at else None,
            'response_snippet': self.response_snippet,
            'application_date': self.application_date.isoformat() if self.application_date else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self) -> str:
        return f'<Application id={self.id} job={self.job_id} to={self.recipient_email!r} status={self.status!r}>'


class Notification(Base):
    __tablename__ = 'notifications'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), default='general', nullable=False)
    related_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'timestamp': self.timestamp.isoformat() if self.timestamp else None,
            'title': self.title,
            'description': self.description,
            'category': self.category,
            'related_item_id': self.related_item_id,
            'is_read': self.is_read,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

class CvVersion(Base):
    __tablename__ = 'cv_versions'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    filepath: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'filename': self.filename,
            'filepath': self.filepath,
            'file_size': self.file_size,
            'uploaded_at': self.uploaded_at.isoformat() if self.uploaded_at else None,
            'is_active': self.is_active,
        }


class ApprovalRequest(Base):
    """A job waiting for the user's Confirm / Cancel decision.

    Created for every scored job that is **below** the auto-apply threshold,
    and for jobs that match well but have no application email address.
    """

    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reason: Mapped[str] = mapped_column(String(64), default="low_match")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(32), nullable=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "job_id": self.job_id,
            "match_score": self.match_score,
            "status": self.status,
            "reason": self.reason,
            "note": self.note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "decided_at": self.decided_at.isoformat() if self.decided_at else None,
            "decided_by": self.decided_by,
        }


class WhatsAppGroup(Base):
    """A WhatsApp group the user wants NOVA to watch for job posts."""

    __tablename__ = "whatsapp_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    invite_link: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_apply: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    messages_imported: Mapped[int] = mapped_column(Integer, default=0)
    jobs_found: Mapped[int] = mapped_column(Integer, default=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "invite_link": self.invite_link,
            "enabled": self.enabled,
            "auto_apply": self.auto_apply,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_scan_at": self.last_scan_at.isoformat() if self.last_scan_at else None,
            "messages_imported": self.messages_imported,
            "jobs_found": self.jobs_found,
        }


class WhatsAppMessage(Base):
    """One imported WhatsApp chat message (raw text is kept for auditing)."""

    __tablename__ = "whatsapp_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    jobs_found: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "group_id": self.group_id,
            "sender": self.sender,
            "message_text": self.message_text,
            "received_at": self.received_at.isoformat() if self.received_at else None,
            "processed": self.processed,
            "jobs_found": self.jobs_found,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class AgentChatMessage(Base):
    """Persisted in-app conversation with the NOVA assistant."""

    __tablename__ = "agent_chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "message": self.message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
