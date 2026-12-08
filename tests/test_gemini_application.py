"""Tests for Gemini application-email generation (network fully mocked)."""

from __future__ import annotations

import json

import pytest

from integrations.gemini_client import (
    GeminiClient,
    GeminiError,
    build_application_prompt,
)


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.calls: list[dict] = []

    def post(self, url, params=None, json=None, timeout=None):  # noqa: A002 - mirrors requests
        self.calls.append({"url": url, "params": params, "json": json, "timeout": timeout})
        return self._response


def _application_payload(
    subject: str = "Application for Python Developer",
    body: str = "Dear Hiring Team, I wish to apply.",
    cover_letter: str = "Dear Hiring Team, full cover letter.",
) -> dict:
    text = json.dumps({"subject": subject, "body": body, "cover_letter": cover_letter})
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_build_application_prompt_includes_cv_role_and_profile():
    prompt = build_application_prompt(
        cv_text="MY CV CONTENT",
        job_title="Python Developer",
        company="TechCorp",
        job_description="Build things",
        applicant_name="Adil",
        github_url="https://github.com/adil",
        linkedin_url="https://www.linkedin.com/in/adil",
    )

    assert "MY CV CONTENT" in prompt
    assert "TechCorp" in prompt
    assert "Python Developer" in prompt
    assert "https://github.com/adil" in prompt
    assert "https://www.linkedin.com/in/adil" in prompt
    # The prompt must forbid inventing facts.
    assert "Never invent" in prompt


def test_generate_application_parses_response_and_sends_prompt():
    session = _FakeSession(_FakeResponse(payload=_application_payload()))
    client = GeminiClient("secret", session=session)

    draft = client.generate_application(
        cv_text="CV TEXT",
        job_title="Python Developer",
        company="TechCorp",
        job_description="Job details",
        applicant_name="Adil",
    )

    assert draft.subject == "Application for Python Developer"
    assert "wish to apply" in draft.body
    assert draft.cover_letter
    assert draft.engine == "gemini"

    call = session.calls[0]
    assert call["params"] == {"key": "secret"}
    assert call["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert call["json"]["generationConfig"]["temperature"] == 0.4
    assert "CV TEXT" in call["json"]["contents"][0]["parts"][0]["text"]


def test_generate_application_raises_when_not_configured():
    with pytest.raises(GeminiError):
        GeminiClient("").generate_application(cv_text="cv", job_title="t", company="c")


def test_generate_application_raises_on_http_error():
    session = _FakeSession(_FakeResponse(status_code=500, text="boom"))
    with pytest.raises(GeminiError):
        GeminiClient("k", session=session).generate_application(
            cv_text="cv", job_title="t", company="c"
        )


def test_generate_application_raises_on_missing_subject_or_body():
    session = _FakeSession(_FakeResponse(payload=_application_payload(subject="")))
    with pytest.raises(GeminiError):
        GeminiClient("k", session=session).generate_application(
            cv_text="cv", job_title="t", company="c"
        )


def test_generate_application_raises_on_unexpected_shape():
    session = _FakeSession(_FakeResponse(payload={"candidates": []}))
    with pytest.raises(GeminiError):
        GeminiClient("k", session=session).generate_application(
            cv_text="cv", job_title="t", company="c"
        )
