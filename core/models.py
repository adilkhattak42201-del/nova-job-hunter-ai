"""Core domain models shared across NOVA Job Hunter AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# Supported source platforms for Milestone 1.
PLATFORM_LINKEDIN = "LinkedIn"
PLATFORM_INDEED = "Indeed"
PLATFORM_UNKNOWN = "Unknown"


@dataclass
class RawEmail:
    """A single Gmail message normalised into a parseable structure.

    ``html_body`` and ``text_body`` hold *untrusted* content received from the
    network - parsers must treat them defensively (never ``eval``/execute).

    The remaining attributes preserve original email metadata (message id,
    thread id, subject, sender, date, snippet) for debugging and verification.
    """

    message_id: str
    subject: str = ""
    sender: str = ""
    date: datetime | None = None
    thread_id: str = ""
    snippet: str = ""
    html_body: str | None = None
    text_body: str | None = None


@dataclass
class ParsedJob:
    """A job posting extracted from an email, before persistence.

    Missing information is represented by an **empty string** here; the
    repository converts empty strings to ``NULL`` at the storage boundary. The
    parser never invents values it cannot read from the email.
    """

    job_title: str = ""
    company_name: str = ""
    location: str = ""
    job_description: str = ""
    job_url: str = ""
    application_email: str = ""
    required_skills: list[str] = field(default_factory=list)
    salary: str = ""
    employment_type: str = ""
    source_platform: str = PLATFORM_UNKNOWN
    email_date: datetime | None = None
    published_at: datetime | None = None
    date_verified: bool = False

    # Provenance (filled from the source email).
    gmail_message_id: str = ""
    gmail_thread_id: str = ""
    email_subject: str = ""
    email_sender: str = ""

    # Quality signals computed after parsing.
    parsing_confidence: float = 0.0
    validation_issues: list[str] = field(default_factory=list)

    # --- Milestone 3: discovery + CV match scoring (optional) ---
    job_category: str = ""
    is_remote: bool = False
    match_score: float | None = None
    match_rationale: str = ""
    discovery_source: str = ""
    audience: str = "self"  # "self" (Adil) | "other" (searched for someone else)

    def is_meaningful(self) -> bool:
        """A job is worth storing only if it has at least a title or a URL."""
        return bool(self.job_title.strip() or self.job_url.strip())
