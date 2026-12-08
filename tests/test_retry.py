"""Tests for the retry helper used around Gmail/network calls."""

import pytest

from core.retry import is_retryable, retry_call

_NO_SLEEP = lambda _seconds: None  # noqa: E731 - simple test helper


def test_retry_succeeds_after_transient_failures():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("temporary")
        return "ok"

    assert retry_call(flaky, retries=5, backoff=0, sleeper=_NO_SLEEP) == "ok"
    assert calls["n"] == 3


def test_retry_gives_up_and_raises_after_max_attempts():
    calls = {"n": 0}

    def always_fails():
        calls["n"] += 1
        raise TimeoutError("still down")

    with pytest.raises(TimeoutError):
        retry_call(always_fails, retries=3, backoff=0, sleeper=_NO_SLEEP)
    assert calls["n"] == 3


def test_non_retryable_error_is_not_retried():
    calls = {"n": 0}

    def permanent():
        calls["n"] += 1
        raise ValueError("permanent failure")

    with pytest.raises(ValueError):
        retry_call(permanent, retries=3, backoff=0, sleeper=_NO_SLEEP)
    assert calls["n"] == 1


def test_on_retry_callback_receives_each_attempt():
    events: list[int] = []

    def flaky():
        raise ConnectionError("x")

    with pytest.raises(ConnectionError):
        retry_call(
            flaky,
            retries=3,
            backoff=0,
            sleeper=_NO_SLEEP,
            on_retry=lambda attempt, _exc: events.append(attempt),
        )
    assert events == [1, 2]


def test_is_retryable_classification():
    assert is_retryable(ConnectionError())
    assert is_retryable(TimeoutError())
    assert not is_retryable(ValueError())
