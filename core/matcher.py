"""CV <-> job match scoring (Milestone 3).

Two engines, in priority order:

1. **Gemini** - when an API key and a CV are configured, the job text and CV
   text are compared by the model and a 0-100 score + rationale are returned.
2. **Deterministic heuristic** - a transparent fallback that scores the overlap
   between the job's required skills / title keywords and the CV. It never
   invents skills and is fully unit-testable.

When no CV is available the matcher returns ``score=None`` (i.e. *not scored*)
rather than fabricating a number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.cv import CvProfile
from core.eligibility import (
    cap_score_for_eligibility,
    eligibility_blockers,
    eligibility_note,
)
from core.skills import extract_skills
from integrations.gemini_client import GeminiClient, GeminiError

# Tokens that carry no matching signal.
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "you", "your", "our", "are", "will", "job",
        "role", "work", "team", "who", "this", "that", "from", "have", "has",
        "years", "year", "experience", "required", "requirements", "responsibilities",
        "skills", "must", "plus", "and/or", "using", "join", "looking", "candidate",
        "developer", "engineer", "specialist", "manager", "analyst", "assistant",
    }
)

_TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+#.]{2,}")


@dataclass
class MatchScore:
    """Result of scoring a single job against the CV."""

    score: float | None  # 0 - 100, or ``None`` when it could not be scored
    rationale: str = ""
    engine: str = "heuristic"  # "gemini" | "heuristic" | "unavailable"


def _tokens(text: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN_RE.findall(text or "")
        if token.lower() not in _STOPWORDS
    }


class JobMatcher:
    """Scores jobs against a CV using Gemini with a deterministic fallback."""

    def __init__(
        self,
        cv_profile: CvProfile | None = None,
        gemini: GeminiClient | None = None,
    ) -> None:
        self._cv = cv_profile
        self._gemini = gemini

    @property
    def cv_loaded(self) -> bool:
        return bool(self._cv and not self._cv.is_empty)

    def score(
        self,
        *,
        title: str = "",
        description: str = "",
        skills: list[str] | None = None,
        company: str = "",
        location: str = "",
    ) -> MatchScore:
        """Return a :class:`MatchScore` for one job."""
        if not self.cv_loaded:
            return MatchScore(
                score=None,
                rationale="No CV loaded - match score not computed.",
                engine="unavailable",
            )

        if self._gemini is not None and self._gemini.is_configured:
            try:
                result = self._gemini_score(title, description, skills, company)
                return self._apply_eligibility(result, title, description, skills, location, company)
            except GeminiError:
                # Fall through to the deterministic scorer.
                pass

        result = self._heuristic_score(title, description, skills)
        return self._apply_eligibility(result, title, description, skills, location, company)

    @staticmethod
    def _apply_eligibility(
        result: MatchScore,
        title: str,
        description: str,
        skills: list[str] | None,
        location: str,
        company: str = "",
    ) -> MatchScore:
        """Cap the score when a job is explicitly out of reach (v5)."""
        blockers = eligibility_blockers(
            title=title,
            description=description,
            skills=skills,
            location=location,
            company=company,
        )
        if not blockers:
            return result

        capped = cap_score_for_eligibility(result.score, blockers)
        note = eligibility_note(blockers)
        rationale = f"{result.rationale} {note}".strip() if result.rationale else note
        return MatchScore(score=capped, rationale=rationale, engine=result.engine)

    # ------------------------------------------------------------------ #
    # Engines
    # ------------------------------------------------------------------ #
    def _gemini_score(
        self, title: str, description: str, skills: list[str] | None, company: str
    ) -> MatchScore:
        job_text = "\n".join(
            part
            for part in (
                f"Title: {title}" if title else "",
                f"Company: {company}" if company else "",
                f"Skills: {', '.join(skills)}" if skills else "",
                description or "",
            )
            if part
        )
        result = self._gemini.score_match(self._cv.text, job_text)  # type: ignore[union-attr]
        return MatchScore(score=result.score, rationale=result.rationale, engine=result.engine)

    def _heuristic_score(
        self, title: str, description: str, skills: list[str] | None
    ) -> MatchScore:
        cv_skills = set(self._cv.skills)  # type: ignore[union-attr]
        cv_text_lower = self._cv.text.lower()  # type: ignore[union-attr]

        job_skills = set(skills or []) | set(extract_skills(title, description or ""))
        title_tokens = _tokens(title)

        weighted: list[tuple[float, float]] = []  # (ratio, weight)
        rationale_bits: list[str] = []

        if job_skills:
            matched = sorted(cv_skills & job_skills)
            skill_ratio = len(matched) / len(job_skills)
            weighted.append((skill_ratio, 0.7))
            if matched:
                rationale_bits.append(
                    f"matched {len(matched)}/{len(job_skills)} skills "
                    f"({', '.join(matched[:6])})"
                )
            else:
                rationale_bits.append(f"0/{len(job_skills)} required skills found in CV")

        if title_tokens:
            hits = {token for token in title_tokens if token in cv_text_lower}
            weighted.append((len(hits) / len(title_tokens), 0.3))

        if not weighted:
            return MatchScore(
                score=0.0,
                rationale="No comparable skills or keywords were found in the job text.",
                engine="heuristic",
            )

        total_weight = sum(weight for _, weight in weighted)
        ratio = sum(r * w for r, w in weighted) / total_weight
        score = round(max(0.0, min(100.0, ratio * 100)), 1)

        rationale = "Heuristic match: " + "; ".join(rationale_bits) if rationale_bits else ""
        return MatchScore(score=score, rationale=rationale, engine="heuristic")


def create_default_matcher() -> JobMatcher:
    """Build a :class:`JobMatcher` from environment-driven settings.

    The CV is loaded from the configured path (``NOVA_CV_PATH`` /
    ``data/cv.pdf``) when it exists; a missing CV simply disables scoring. The
    Gemini engine activates only when an API key is configured.
    """
    from config.settings import get_settings
    from core.cv import CvError, load_cv_profile, resolve_active_cv_path
    from integrations.gemini_client import create_default_gemini_client

    settings = get_settings()
    cv_path = resolve_active_cv_path(settings.cv_path)
    cv_profile = None
    if cv_path is not None:
        try:
            cv_profile = load_cv_profile(cv_path)
        except CvError:
            cv_profile = None
    return JobMatcher(cv_profile, create_default_gemini_client())
