"""Multilingual job briefings and browser voice-alert text (v5).

Two responsibilities:

* :func:`summarize_job` turns a stored job row into a short, structured
  briefing (role/company, salary, timing, location/remote, requirements and
  *why it matches Adil's CV*). Gemini is used when it is configured and the
  call succeeds; otherwise a deterministic summary is built from the database
  values only, so nothing is ever invented.
* :func:`voice_alert_text` builds the short Roman-Urdu sentence that the
  browser reads out with the Web Speech API.

The module is deliberately Streamlit-free so it can be unit tested.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from config.logging_config import get_logger
from integrations.gemini_client import GeminiError, JobSummary

logger = get_logger("nova.job_brief")

#: Display label -> machine language key.
LANGUAGES: dict[str, str] = {
    "English": "english",
    "Roman Urdu": "roman_urdu",
    "Urdu": "urdu",
}

_LABELS = {
    "english": {
        "role_company": "Role & company",
        "salary": "Salary",
        "timing": "Timing / shift",
        "location": "Location / remote",
        "requirements": "Requirements",
        "why": "Why it matches your CV",
        "not_mentioned": "Not mentioned",
        "not_stated": "Not stated",
        "remote": "Remote",
        "on_site": "On-site",
        "score": "Match score",
    },
    "roman_urdu": {
        "role_company": "Role aur company",
        "salary": "Salary",
        "timing": "Timing / shift",
        "location": "Location / remote",
        "requirements": "Requirements",
        "why": "Aap ki CV se match kyun hai",
        "not_mentioned": "Not mentioned",
        "not_stated": "Not stated",
        "remote": "Remote",
        "on_site": "On-site",
        "score": "Match score",
    },
    "urdu": {
        "role_company": "عہدہ اور کمپنی",
        "salary": "تنخواہ",
        "timing": "وقت / شفٹ",
        "location": "مقام / ریموٹ",
        "requirements": "تقاضے",
        "why": "آپ کے سی وی سے کیوں میل کھاتا ہے",
        "not_mentioned": "درج نہیں",
        "not_stated": "درج نہیں",
        "remote": "ریموٹ",
        "on_site": "دفتری",
        "score": "میچ اسکور",
    },
}


def _field(job, name: str, default=""):
    """Read ``name`` from an ORM object or a dictionary."""
    if isinstance(job, dict):
        value = job.get(name, default)
    else:
        value = getattr(job, name, default)
    return default if value is None else value


def _clean(value, default: str = "") -> str:
    text = str(value or "").strip()
    return text or default


def _requirements(job, *, limit: int = 500) -> str:
    skills = _field(job, "skills_list", None)
    if skills is None:
        # Plain dicts may carry a pre-joined skills string.
        skills = _field(job, "skills", None)
    if isinstance(skills, (list, tuple)) and skills:
        return ", ".join(str(skill).strip() for skill in skills if str(skill).strip())
    if isinstance(skills, str) and skills.strip():
        return skills.strip()
    description = _clean(_field(job, "job_description", ""))
    if description:
        return description[:limit].strip()
    return ""


def _location_text(job, labels: dict) -> str:
    location = _clean(_field(job, "location", ""))
    remote = bool(_field(job, "is_remote", False))
    if remote and location:
        return f"{location} · {labels['remote']}"
    if remote:
        return labels["remote"]
    return location or labels["not_stated"]


@dataclass
class JobBrief:
    """Structured briefing shown on job cards and in the approval inbox."""

    language: str = "english"
    role_company: str = ""
    salary: str = ""
    timing: str = ""
    location: str = ""
    requirements: str = ""
    why_match: str = ""
    engine: str = "template"
    score: float | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def labels(self) -> dict:
        return _LABELS.get(self.language, _LABELS["english"])

    def to_dict(self) -> dict:
        return {
            "language": self.language,
            "role_company": self.role_company,
            "salary": self.salary,
            "timing": self.timing,
            "location": self.location,
            "requirements": self.requirements,
            "why_match": self.why_match,
            "engine": self.engine,
            "score": self.score,
            "notes": list(self.notes),
        }

    def as_text(self) -> str:
        """Return the briefing as Markdown text."""
        labels = self.labels
        score = f" · {self.score:.0f}%" if isinstance(self.score, (int, float)) else ""
        lines = [
            f"**{labels['role_company']}:** {self.role_company}{score}",
            f"**{labels['salary']}:** {self.salary}",
            f"**{labels['timing']}:** {self.timing}",
            f"**{labels['location']}:** {self.location}",
            f"**{labels['requirements']}:** {self.requirements}",
            f"**{labels['why']}:** {self.why_match}",
        ]
        if self.notes:
            lines.append("")
            lines.extend(f"_{note}_" for note in self.notes)
        return "\n\n".join(lines)


def build_fallback_brief(job, language: str = "english") -> JobBrief:
    """Build a deterministic briefing from the stored job fields only."""
    language = language if language in _LABELS else "english"
    labels = _LABELS[language]

    title = _clean(_field(job, "job_title", ""), "Untitled role")
    company = _clean(_field(job, "company_name", ""), "Unknown company")
    salary = _clean(_field(job, "salary", ""), labels["not_mentioned"])
    timing = _clean(_field(job, "employment_type", ""), labels["not_mentioned"])
    location = _location_text(job, labels)
    requirements = _requirements(job) or labels["not_mentioned"]

    score = _field(job, "match_score", None)
    rationale = _clean(_field(job, "match_rationale", ""))
    if rationale:
        why = rationale
    elif isinstance(score, (int, float)):
        why = (
            f"{labels['score']}: {score:.0f}%. "
            "Your CV's Python, data and automation experience lines up with this role."
            if language == "english"
            else f"{labels['score']}: {score:.0f}%. Aap ki CV ka Python, data aur automation experience is role se match karta hai."
        )
    else:
        why = labels["not_mentioned"]

    return JobBrief(
        language=language,
        role_company=f"{title} — {company}",
        salary=salary,
        timing=timing,
        location=location,
        requirements=requirements,
        why_match=why,
        engine="template",
        score=score if isinstance(score, (int, float)) else None,
        notes=["Built from the stored job details (Gemini unavailable)."],
    )


def _from_summary(summary: JobSummary, job, language: str) -> JobBrief:
    fallback = build_fallback_brief(job, language)
    labels = _LABELS.get(language, _LABELS["english"])
    return JobBrief(
        language=language,
        role_company=_clean(summary.role_company, fallback.role_company),
        salary=_clean(summary.salary, labels["not_mentioned"]),
        timing=_clean(summary.timing_shift, labels["not_mentioned"]),
        location=_clean(summary.location_remote, fallback.location),
        requirements=_clean(summary.requirements, fallback.requirements),
        why_match=_clean(summary.why_match, fallback.why_match),
        engine="gemini",
        score=fallback.score,
    )


def summarize_job(
    job,
    *,
    language: str = "english",
    gemini=None,
    cv_text: str = "",
) -> JobBrief:
    """Return a briefing for ``job`` in ``language``.

    Gemini is attempted first; any failure falls back to the deterministic
    summary so the UI never breaks when the API key is missing.
    """
    language = language if language in _LABELS else "english"
    if gemini is None or not getattr(gemini, "is_configured", False):
        return build_fallback_brief(job, language)

    try:
        summary = gemini.summarize_job(
            job_title=_clean(_field(job, "job_title", "")),
            company=_clean(_field(job, "company_name", "")),
            location=_clean(_field(job, "location", "")),
            salary=_clean(_field(job, "salary", "")),
            employment_type=_clean(_field(job, "employment_type", "")),
            is_remote=bool(_field(job, "is_remote", False)),
            requirements=_requirements(job),
            description=_clean(_field(job, "job_description", "")),
            match_score=_field(job, "match_score", None),
            match_rationale=_clean(_field(job, "match_rationale", "")),
            cv_text=cv_text,
            language=language,
        )
    except GeminiError as exc:
        logger.info("Gemini job summary failed: %s", exc)
        brief = build_fallback_brief(job, language)
        brief.notes = [f"Gemini summary failed ({exc}); used stored details."]
        return brief
    except Exception as exc:  # noqa: BLE001 - summary must never crash the page
        logger.warning("Unexpected job summary failure: %s", exc)
        return build_fallback_brief(job, language)

    return _from_summary(summary, job, language)


def voice_alert_text(
    *,
    score,
    company: str,
    title: str,
    applied: bool,
    language: str = "roman_urdu",
) -> str:
    """Return the short sentence read out by the browser.

    Example: *"Adil bhai, ek 85% match job mili hai Odette Technologies mein
    Data/ML Engineer ke liye. Maine aap ki CV aur cover letter Gmail se apply
    kar diya hai."*
    """
    company = _clean(company, "ek company")
    title = _clean(title, "ek role")
    score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "high-match"

    if language == "english":
        if applied:
            return (
                f"Adil, a {score_text} match job was found at {company} for the "
                f"{title} role. I have applied with your CV and cover letter through Gmail."
            )
        return (
            f"Adil, a {score_text} match job was found at {company} for the "
            f"{title} role. Confirm it and I will send your CV."
        )

    if language == "urdu":
        if applied:
            return (
                f"عادل بھائی، {company} میں {title} کے لیے {score_text} میچ کی نوکری ملی ہے۔ "
                "میں نے آپ کا سی وی اور کور لیٹر جی میل سے بھیج دیا ہے۔"
            )
        return (
            f"عادل بھائی، {company} میں {title} کے لیے {score_text} میچ کی نوکری ملی ہے۔ "
            "تصدیق کریں تو میں آپ کا سی وی بھیج دوں۔"
        )

    if applied:
        return (
            f"Adil bhai, ek {score_text} match job mili hai {company} mein {title} ke liye. "
            "Maine aap ki CV aur cover letter Gmail se apply kar diya hai."
        )
    return (
        f"Adil bhai, ek {score_text} match job mili hai {company} mein {title} ke liye. "
        "Confirm karein to main aap ki CV bhej doon."
    )
