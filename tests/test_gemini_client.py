"""Tests for the Gemini REST client (network fully mocked)."""

from __future__ import annotations

import json

import pytest

from integrations.gemini_client import GeminiClient, GeminiError, build_match_prompt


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


def _success_payload(score: float, rationale: str = "ok") -> dict:
    body = json.dumps({"score": score, "rationale": rationale})
    return {"candidates": [{"content": {"parts": [{"text": body}]}}]}


def test_is_configured_reflects_api_key():
    assert GeminiClient("key").is_configured is True
    assert GeminiClient("").is_configured is False
    assert GeminiClient(None).is_configured is False


def test_score_match_parses_response_and_sends_prompt():
    session = _FakeSession(_FakeResponse(payload=_success_payload(87.5, "good fit")))
    client = GeminiClient("secret", session=session)

    result = client.score_match("CV TEXT", "JOB TEXT")

    assert result.score == 87.5
    assert result.rationale == "good fit"
    assert result.engine == "gemini"
    call = session.calls[0]
    assert "key=secret" not in call["url"]  # key passed as a query param, not in the URL
    assert call["params"] == {"key": "secret"}
    assert "CV TEXT" in call["json"]["contents"][0]["parts"][0]["text"]
    assert call["json"]["generationConfig"]["responseMimeType"] == "application/json"


def test_score_match_clamps_out_of_range_scores():
    session = _FakeSession(_FakeResponse(payload=_success_payload(250)))
    assert GeminiClient("k", session=session).score_match("a", "b").score == 100.0

    session = _FakeSession(_FakeResponse(payload=_success_payload(-10)))
    assert GeminiClient("k", session=session).score_match("a", "b").score == 0.0


def test_score_match_raises_when_not_configured():
    with pytest.raises(GeminiError):
        GeminiClient("").score_match("a", "b")


def test_score_match_raises_on_http_error():
    session = _FakeSession(_FakeResponse(status_code=403, text="forbidden"))
    with pytest.raises(GeminiError):
        GeminiClient("k", session=session).score_match("a", "b")


def test_score_match_raises_on_unexpected_shape():
    session = _FakeSession(_FakeResponse(payload={"candidates": []}))
    with pytest.raises(GeminiError):
        GeminiClient("k", session=session).score_match("a", "b")


def test_build_match_prompt_includes_both_documents():
    prompt = build_match_prompt("MY CV", "THE JOB")
    assert "MY CV" in prompt
    assert "THE JOB" in prompt
