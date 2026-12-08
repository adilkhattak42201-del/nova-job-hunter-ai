"""Parsing-confidence scoring for extracted jobs.

Confidence is a deterministic, explainable score in the range ``0.0 - 1.0``
derived purely from which fields could be read from the email. It is used to
flag low-quality extractions for manual review; it never fabricates data.
"""

from __future__ import annotations

from core.models import PLATFORM_UNKNOWN, ParsedJob

# Field weights sum to 1.0.  A fully-populated, platform-tagged job scores 1.0.
_WEIGHT_TITLE = 0.20
_WEIGHT_COMPANY = 0.15
_WEIGHT_LOCATION = 0.10
_WEIGHT_URL = 0.20
_WEIGHT_DESCRIPTION = 0.10
_WEIGHT_PLATFORM = 0.10
_WEIGHT_SKILLS = 0.08
_WEIGHT_SALARY = 0.04
_WEIGHT_EMPLOYMENT = 0.03

# A description shorter than this is treated as "not really present".
_MIN_DESCRIPTION_LEN = 40

# Band thresholds.
_HIGH_THRESHOLD = 0.75
_MEDIUM_THRESHOLD = 0.50


def _present(value: str | None) -> bool:
    return bool((value or "").strip())


def compute_confidence(job: ParsedJob) -> float:
    """Return a deterministic confidence score for a parsed job.

    The score reflects how complete the extraction is - it does **not** measure
    whether the job is "real", only how much trustworthy information we hold.
    """
    score = 0.0

    if _present(job.job_title):
        score += _WEIGHT_TITLE
    if _present(job.company_name):
        score += _WEIGHT_COMPANY
    if _present(job.location):
        score += _WEIGHT_LOCATION
    if _present(job.job_url):
        score += _WEIGHT_URL
    if _present(job.job_description) and len(job.job_description.strip()) >= _MIN_DESCRIPTION_LEN:
        score += _WEIGHT_DESCRIPTION
    if _present(job.source_platform) and job.source_platform != PLATFORM_UNKNOWN:
        score += _WEIGHT_PLATFORM
    if job.required_skills:
        score += _WEIGHT_SKILLS
    if _present(job.salary):
        score += _WEIGHT_SALARY
    if _present(job.employment_type):
        score += _WEIGHT_EMPLOYMENT

    return round(min(score, 1.0), 3)


def confidence_band(score: float) -> str:
    """Map a numeric confidence to ``"high"``, ``"medium"`` or ``"low"``."""
    if score >= _HIGH_THRESHOLD:
        return "high"
    if score >= _MEDIUM_THRESHOLD:
        return "medium"
    return "low"
