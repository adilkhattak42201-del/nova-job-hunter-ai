"""Validation and cleaning of extracted job fields.

All email content is treated as **untrusted**. Before a job is persisted we:

* reject structural garbage (control characters),
* validate that URLs are absolute ``http(s)`` links,
* validate that email addresses are syntactically plausible,
* drop invalid values (rather than keeping junk),
* record the issues found so they can be surfaced for review.

Nothing is ever *invented*; invalid fields are simply cleared.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from core.models import ParsedJob

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

# C0/C1 control characters except tab (\x09) and newline (\x0a).
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_ALLOWED_SCHEMES = ("http", "https")


def sanitize_text(value: str | None, *, limit: int | None = None) -> str:
    """Strip control characters and normalise whitespace of untrusted text."""
    if not value:
        return ""
    text = _CONTROL_RE.sub("", value)
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if limit is not None and len(text) > limit:
        text = text[:limit]
    return text


def is_valid_url(url: str | None) -> bool:
    """Return ``True`` for an absolute, well-formed ``http(s)`` URL."""
    candidate = (url or "").strip()
    if not candidate:
        return False
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return False
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        return False
    if not parsed.netloc or "." not in parsed.netloc:
        return False
    return True


def is_valid_email(email: str | None) -> bool:
    """Return ``True`` for a syntactically plausible email address."""
    candidate = (email or "").strip()
    if not candidate or len(candidate) > 320:
        return False
    return bool(_EMAIL_RE.match(candidate))


@dataclass
class ValidationReport:
    """Issues discovered while validating a single job."""

    issues: list[str] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return not self.issues

    def add(self, issue: str) -> None:
        if issue not in self.issues:
            self.issues.append(issue)


def validate_and_clean(job: ParsedJob) -> tuple[ParsedJob, list[str]]:
    """Return a sanitised copy of ``job`` plus the list of issues found.

    Invalid URLs/emails are cleared (set to ``""``) so that no junk is stored.
    """
    report = ValidationReport()

    job.job_title = sanitize_text(job.job_title, limit=512)
    job.company_name = sanitize_text(job.company_name, limit=512)
    job.location = sanitize_text(job.location, limit=512)
    job.salary = sanitize_text(job.salary, limit=255)
    job.employment_type = sanitize_text(job.employment_type, limit=64)
    job.job_description = sanitize_text(job.job_description, limit=20_000)
    job.job_url = sanitize_text(job.job_url, limit=2048)
    job.application_email = sanitize_text(job.application_email, limit=320)
    job.required_skills = [sanitize_text(skill, limit=64) for skill in job.required_skills if sanitize_text(skill)]
    job.required_skills = list(dict.fromkeys(job.required_skills))

    if job.job_url and not is_valid_url(job.job_url):
        report.add("invalid_url")
        job.job_url = ""

    if job.application_email and not is_valid_email(job.application_email):
        report.add("invalid_application_email")
        job.application_email = ""

    if not job.company_name:
        report.add("missing_company")
    if not job.location:
        report.add("missing_location")
    if not job.job_url:
        report.add("missing_url")
    if not job.required_skills:
        report.add("missing_skills")

    return job, report.issues
