"""Tests for the JobMatcher (Gemini-first with deterministic fallback)."""

from __future__ import annotations

import pytest

from core.cv import CvProfile
from core.matcher import JobMatcher
from integrations.gemini_client import GeminiError


def _cv() -> CvProfile:
    return CvProfile(
        text="python django sql aws docker",
        skills=["Python", "Django", "SQL", "AWS", "Docker"],
        word_count=5,
    )


def test_no_cv_returns_unavailable_score():
    result = JobMatcher(None).score(title="Python Developer", skills=["Python"])
    assert result.score is None
    assert result.engine == "unavailable"


def test_empty_cv_is_treated_as_not_loaded():
    matcher = JobMatcher(CvProfile(text="", skills=[], word_count=0))
    assert matcher.cv_loaded is False
    assert matcher.score(title="Python Developer").score is None


def test_heuristic_scores_skill_overlap():
    result = JobMatcher(_cv()).score(
        title="Python Developer",
        description="",
        skills=["Python", "Django", "Kubernetes"],
    )
    assert result.engine == "heuristic"
    assert result.score == pytest.approx(76.7, abs=0.3)


def test_heuristic_zero_when_nothing_comparable():
    result = JobMatcher(_cv()).score(title="", description="", skills=[])
    assert result.engine == "heuristic"
    assert result.score == 0.0


def test_gemini_error_falls_back_to_heuristic():
    class _BoomGemini:
        is_configured = True

        def score_match(self, _cv_text, _job_text):
            raise GeminiError("boom")

    matcher = JobMatcher(_cv(), _BoomGemini())
    result = matcher.score(title="Python Developer", skills=["Python", "Django"])
    assert result.engine == "heuristic"
    assert result.score is not None


def test_gemini_used_when_configured():
    class _FakeGemini:
        is_configured = True

        def score_match(self, _cv_text, _job_text):
            from integrations.gemini_client import MatchResult

            return MatchResult(score=88.0, rationale="strong", engine="gemini")

    result = JobMatcher(_cv(), _FakeGemini()).score(title="Python Developer")
    assert result.engine == "gemini"
    assert result.score == 88.0
    assert result.rationale == "strong"
