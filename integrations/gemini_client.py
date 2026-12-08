"""Google Gemini client (REST) for CV <-> job match scoring (Milestone 3).

Why REST instead of a vendor SDK?
---------------------------------
The official ``google-generativeai`` package pulls in ``protobuf>=6`` which
conflicts with Streamlit (which requires ``protobuf<6``). Calling the public
REST endpoint with ``requests`` keeps the dependency graph compatible while
providing identical functionality.

Security / privacy notes
------------------------
* The API key is read from configuration (env / INI) and is never logged or
  hardcoded.
* Only the CV **text** and the job's text are sent - no files are uploaded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import requests

from config.logging_config import get_logger

DEFAULT_MODEL = "gemini-2.5-flash"
_API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"

# Structured-output schema: the model must reply with a score + rationale.
_RESPONSE_SCHEMA: dict = {
    "type": "OBJECT",
    "properties": {
        "score": {
            "type": "NUMBER",
            "description": "Suitability of the candidate CV for this job, 0-100.",
        },
        "rationale": {
            "type": "STRING",
            "description": "One or two sentences explaining the score.",
        },
    },
    "required": ["score", "rationale"],
}

# Structured-output schema for application-email generation (Milestone 4).
_APPLICATION_SCHEMA: dict = {
    "type": "OBJECT",
    "properties": {
        "subject": {
            "type": "STRING",
            "description": "A concise, professional email subject line naming the role.",
        },
        "body": {
            "type": "STRING",
            "description": "A short, professional application email body (plain text).",
        },
        "cover_letter": {
            "type": "STRING",
            "description": "A complete, tailored one-page cover letter in plain text.",
        },
    },
    "required": ["subject", "body", "cover_letter"],
}

# Structured-output schema for the multilingual job briefing (v5).
_JOB_SUMMARY_SCHEMA: dict = {
    "type": "OBJECT",
    "properties": {
        "role_company": {
            "type": "STRING",
            "description": "The role title and company name in one line.",
        },
        "salary": {
            "type": "STRING",
            "description": "Salary if stated, otherwise the exact words 'Not mentioned'.",
        },
        "timing_shift": {
            "type": "STRING",
            "description": "Working hours / shift / timing if stated, else 'Not mentioned'.",
        },
        "location_remote": {
            "type": "STRING",
            "description": "Location and whether the role is remote / on-site.",
        },
        "requirements": {
            "type": "STRING",
            "description": "The key skills and requirements, as a short list.",
        },
        "why_match": {
            "type": "STRING",
            "description": "Why this job matches the candidate's CV, using only CV evidence.",
        },
    },
    "required": [
        "role_company",
        "salary",
        "timing_shift",
        "location_remote",
        "requirements",
        "why_match",
    ],
}


class GeminiError(RuntimeError):
    """Raised when the Gemini API cannot be reached or returns an error."""


@dataclass
class MatchResult:
    """Outcome of comparing a CV against a job description."""

    score: float  # 0 - 100
    rationale: str = ""
    engine: str = "gemini"  # "gemini" | "heuristic" | "unavailable"


@dataclass
class ApplicationDraft:
    """A generated application email + cover letter."""

    subject: str = ""
    body: str = ""
    cover_letter: str = ""
    engine: str = "gemini"  # "gemini" | "template"


@dataclass
class JobSummary:
    """A structured, multilingual briefing for one job posting."""

    role_company: str = ""
    salary: str = ""
    timing_shift: str = ""
    location_remote: str = ""
    requirements: str = ""
    why_match: str = ""
    engine: str = "gemini"  # "gemini" | "template"

    def to_dict(self) -> dict:
        return {
            "role_company": self.role_company,
            "salary": self.salary,
            "timing_shift": self.timing_shift,
            "location_remote": self.location_remote,
            "requirements": self.requirements,
            "why_match": self.why_match,
            "engine": self.engine,
        }


_LANGUAGE_INSTRUCTIONS = {
    "english": "Write the briefing in clear, professional English.",
    "roman_urdu": (
        "Write the briefing in natural Roman Urdu (Urdu written with English "
        "letters), the way a Pakistani professional speaks. Keep technical terms "
        "in English."
    ),
    "urdu": "Write the briefing in proper Urdu script (اردو).",
}


def build_match_prompt(cv_text: str, job_text: str) -> str:
    """Build the instruction sent to Gemini for a single match score."""
    return (
        "You are an expert technical recruiter. Compare the candidate's CV with "
        "the job description and rate how well the candidate matches.\n\n"
        "Scoring guidance:\n"
        "- 80-100: strong overlap in required skills, seniority and domain.\n"
        "- 50-79: partial overlap; several required skills missing.\n"
        "- 0-49: little to no overlap.\n"
        "Base the score only on evidence present in the CV and the job. Do not "
        "invent skills the candidate does not have. Respond as JSON with a "
        "'score' (0-100) and a short 'rationale'.\n\n"
        f"=== CANDIDATE CV ===\n{cv_text}\n\n"
        f"=== JOB ===\n{job_text}\n"
    )


def build_application_prompt(
    *,
    cv_text: str,
    job_title: str,
    company: str,
    job_description: str = "",
    applicant_name: str = "",
    github_url: str = "",
    linkedin_url: str = "",
) -> str:
    """Build the instruction sent to Gemini to draft an application email."""
    profile_lines = []
    if applicant_name:
        profile_lines.append(f"Name: {applicant_name}")
    if github_url:
        profile_lines.append(f"GitHub: {github_url}")
    if linkedin_url:
        profile_lines.append(f"LinkedIn: {linkedin_url}")
    profile = "\n".join(profile_lines) or "(not provided)"

    return (
        "You are an expert career coach writing a job application on behalf of a "
        "candidate. Write a professional, specific, and concise application email "
        "and a tailored cover letter for the role below.\n\n"
        "Rules:\n"
        "- Use ONLY facts that appear in the candidate's CV. Never invent skills, "
        "employers, degrees, certifications or achievements.\n"
        "- Address the company by name and reference the specific role.\n"
        "- Plain text only, no markdown, no placeholders like [Company].\n"
        "- Return JSON with 'subject', 'body' (the short email) and "
        "'cover_letter' (the full letter).\n\n"
        f"=== CANDIDATE PROFILE ===\n{profile}\n\n"
        f"=== CANDIDATE CV ===\n{cv_text}\n\n"
        f"=== TARGET ROLE ===\nCompany: {company or '(not provided)'}\n"
        f"Title: {job_title or '(not provided)'}\n"
        f"Description:\n{job_description or '(not provided)'}\n"
    )


def build_summary_prompt(
    *,
    job_title: str = "",
    company: str = "",
    location: str = "",
    salary: str = "",
    employment_type: str = "",
    is_remote: bool = False,
    requirements: str = "",
    description: str = "",
    match_score: float | None = None,
    match_rationale: str = "",
    cv_text: str = "",
    language: str = "english",
) -> str:
    """Build the instruction sent to Gemini for a multilingual job briefing."""
    instruction = _LANGUAGE_INSTRUCTIONS.get(language, _LANGUAGE_INSTRUCTIONS["english"])
    remote_text = "Remote" if is_remote else "On-site / not stated"
    return (
        "You are NOVA, a career assistant preparing a short job briefing for "
        "Muhammad Adil, a Pakistan-based developer. "
        f"{instruction}\n\n"
        "Rules:\n"
        "- Use ONLY the job details and CV evidence below. Never invent salary, "
        "timing, location, skills or experience.\n"
        "- If the salary is not stated, write exactly 'Not mentioned' "
        "(or the correct equivalent in the requested language).\n"
        "- Keep every field short and practical (1-3 sentences).\n"
        "- Return JSON with: role_company, salary, timing_shift, location_remote, "
        "requirements, why_match.\n\n"
        f"=== JOB ===\nCompany: {company or '(not provided)'}\n"
        f"Title: {job_title or '(not provided)'}\n"
        f"Location: {location or '(not provided)'}\n"
        f"Remote: {remote_text}\n"
        f"Salary: {salary or '(not mentioned)'}\n"
        f"Employment type / timing: {employment_type or '(not mentioned)'}\n"
        f"Requirements / skills: {requirements or '(not provided)'}\n"
        f"Description:\n{description or '(not provided)'}\n\n"
        f"=== MATCH ===\nScore: {match_score if match_score is not None else '(not scored)'}\n"
        f"Rationale: {match_rationale or '(none)'}\n\n"
        f"=== CANDIDATE CV (for why_match only) ===\n{cv_text or '(not provided)'}\n"
    )


class GeminiClient:
    """Thin wrapper over the Gemini ``generateContent`` REST endpoint."""

    def __init__(
        self,
        api_key: str | None,
        model: str = DEFAULT_MODEL,
        *,
        timeout: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        self._timeout = timeout
        self._session = session or requests.Session()
        self._logger = get_logger("nova.gemini")

    @property
    def is_configured(self) -> bool:
        """Return ``True`` when an API key is available."""
        return bool(self._api_key)

    @property
    def model(self) -> str:
        return self._model

    def score_match(self, cv_text: str, job_text: str) -> MatchResult:
        """Return a :class:`MatchResult` comparing ``cv_text`` with ``job_text``.

        Raises :class:`GeminiError` on any network/API failure so the caller can
        fall back to a deterministic scorer.
        """
        if not self.is_configured:
            raise GeminiError("GEMINI_API_KEY is not configured.")

        url = f"{_API_ROOT}/{self._model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": build_match_prompt(cv_text, job_text)}]}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": _RESPONSE_SCHEMA,
            },
        }

        try:
            response = self._session.post(
                url,
                params={"key": self._api_key},
                json=payload,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise GeminiError(f"Gemini request failed: {exc}") from exc

        if response.status_code != 200:
            raise GeminiError(
                f"Gemini API returned HTTP {response.status_code}: {response.text[:200]}"
            )

        return self._parse_response(response.json())

    @staticmethod
    def _parse_response(data: dict) -> MatchResult:
        """Extract the score + rationale from a ``generateContent`` response."""
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise GeminiError(f"Unexpected Gemini response shape: {exc}") from exc

        try:
            score = float(parsed["score"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GeminiError(f"Gemini response missing a numeric score: {exc}") from exc

        score = max(0.0, min(100.0, score))
        rationale = str(parsed.get("rationale", "")).strip()
        return MatchResult(score=round(score, 1), rationale=rationale, engine="gemini")

    def generate_text(self, prompt: str, *, temperature: float = 0.3) -> str:
        """Return a plain-text answer for the in-app assistant.

        Raises :class:`GeminiError` on any failure so the caller can fall back
        to a deterministic reply.
        """
        if not self.is_configured:
            raise GeminiError("GEMINI_API_KEY is not configured.")

        url = f"{_API_ROOT}/{self._model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        try:
            response = self._session.post(
                url,
                params={"key": self._api_key},
                json=payload,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise GeminiError(f"Gemini request failed: {exc}") from exc

        if response.status_code != 200:
            raise GeminiError(
                f"Gemini API returned HTTP {response.status_code}: {response.text[:200]}"
            )

        try:
            text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError(f"Unexpected Gemini response shape: {exc}") from exc
        return str(text).strip()

    def generate_application(
        self,
        *,
        cv_text: str,
        job_title: str,
        company: str,
        job_description: str = "",
        applicant_name: str = "",
        github_url: str = "",
        linkedin_url: str = "",
    ) -> ApplicationDraft:
        """Draft a job-specific application email + cover letter.

        Raises :class:`GeminiError` on any failure so the caller can fall back
        to a deterministic template.
        """
        if not self.is_configured:
            raise GeminiError("GEMINI_API_KEY is not configured.")

        url = f"{_API_ROOT}/{self._model}:generateContent"
        prompt = build_application_prompt(
            cv_text=cv_text,
            job_title=job_title,
            company=company,
            job_description=job_description,
            applicant_name=applicant_name,
            github_url=github_url,
            linkedin_url=linkedin_url,
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.4,
                "responseMimeType": "application/json",
                "responseSchema": _APPLICATION_SCHEMA,
            },
        }

        try:
            response = self._session.post(
                url,
                params={"key": self._api_key},
                json=payload,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise GeminiError(f"Gemini request failed: {exc}") from exc

        if response.status_code != 200:
            raise GeminiError(
                f"Gemini API returned HTTP {response.status_code}: {response.text[:200]}"
            )

        return self._parse_application(response.json())

    @staticmethod
    def _parse_application(data: dict) -> ApplicationDraft:
        """Extract the subject/body/cover letter from a response."""
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise GeminiError(f"Unexpected Gemini response shape: {exc}") from exc

        subject = str(parsed.get("subject", "")).strip()
        body = str(parsed.get("body", "")).strip()
        cover_letter = str(parsed.get("cover_letter", "")).strip()
        if not subject or not body:
            raise GeminiError("Gemini response is missing a subject or body.")
        return ApplicationDraft(
            subject=subject, body=body, cover_letter=cover_letter, engine="gemini"
        )

    def summarize_job(
        self,
        *,
        job_title: str = "",
        company: str = "",
        location: str = "",
        salary: str = "",
        employment_type: str = "",
        is_remote: bool = False,
        requirements: str = "",
        description: str = "",
        match_score: float | None = None,
        match_rationale: str = "",
        cv_text: str = "",
        language: str = "english",
    ) -> JobSummary:
        """Return a structured multilingual briefing for one job.

        Raises :class:`GeminiError` on any failure so the caller can fall back
        to a deterministic briefing.
        """
        if not self.is_configured:
            raise GeminiError("GEMINI_API_KEY is not configured.")

        url = f"{_API_ROOT}/{self._model}:generateContent"
        prompt = build_summary_prompt(
            job_title=job_title,
            company=company,
            location=location,
            salary=salary,
            employment_type=employment_type,
            is_remote=is_remote,
            requirements=requirements,
            description=description,
            match_score=match_score,
            match_rationale=match_rationale,
            cv_text=cv_text,
            language=language,
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json",
                "responseSchema": _JOB_SUMMARY_SCHEMA,
            },
        }

        try:
            response = self._session.post(
                url,
                params={"key": self._api_key},
                json=payload,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise GeminiError(f"Gemini request failed: {exc}") from exc

        if response.status_code != 200:
            raise GeminiError(
                f"Gemini API returned HTTP {response.status_code}: {response.text[:200]}"
            )

        return self._parse_summary(response.json())

    @staticmethod
    def _parse_summary(data: dict) -> JobSummary:
        """Extract the briefing fields from a response."""
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise GeminiError(f"Unexpected Gemini response shape: {exc}") from exc

        summary = JobSummary(
            role_company=str(parsed.get("role_company", "")).strip(),
            salary=str(parsed.get("salary", "")).strip(),
            timing_shift=str(parsed.get("timing_shift", "")).strip(),
            location_remote=str(parsed.get("location_remote", "")).strip(),
            requirements=str(parsed.get("requirements", "")).strip(),
            why_match=str(parsed.get("why_match", "")).strip(),
            engine="gemini",
        )
        if not summary.role_company and not summary.requirements:
            raise GeminiError("Gemini response is missing the briefing fields.")
        return summary


def create_default_gemini_client() -> GeminiClient:
    """Build a :class:`GeminiClient` from environment-driven settings."""
    from config.settings import get_settings

    settings = get_settings()
    return GeminiClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        timeout=settings.gemini_timeout,
    )
