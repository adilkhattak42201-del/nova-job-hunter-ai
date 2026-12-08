"""Tests for the email processing history and sync-state store."""

from core.status import ProcessingStatus
from database.history import EmailMeta


def test_record_and_query(history_repository):
    meta = EmailMeta(message_id="m1", subject="Alert", sender="jobs@linkedin.com", snippet="snip")
    row = history_repository.record("m1", ProcessingStatus.SUCCESS, meta=meta, job_count=2)

    assert row.status == ProcessingStatus.SUCCESS
    assert row.job_count == 2
    assert history_repository.is_processed("m1") is True
    assert history_repository.is_processed("nope") is False
    assert history_repository.count() == 1


def test_status_counts(history_repository):
    history_repository.record("m1", ProcessingStatus.SUCCESS)
    history_repository.record("m2", ProcessingStatus.FAILED, error="boom")
    history_repository.record("m3", ProcessingStatus.NEEDS_REVIEW)

    assert history_repository.status_counts() == {
        ProcessingStatus.SUCCESS: 1,
        ProcessingStatus.FAILED: 1,
        ProcessingStatus.NEEDS_REVIEW: 1,
    }


def test_filter_new_returns_only_unprocessed(history_repository):
    history_repository.record("m1", ProcessingStatus.SUCCESS)
    assert history_repository.filter_new(["m1", "m2", "m3"]) == ["m2", "m3"]


def test_recording_again_increments_attempts(history_repository):
    history_repository.record("m1", ProcessingStatus.FAILED, error="first")
    row = history_repository.record("m1", ProcessingStatus.SUCCESS)

    assert row.attempts == 2
    assert row.status == ProcessingStatus.SUCCESS
    assert history_repository.count() == 1


def test_invalid_status_falls_back_to_needs_review(history_repository):
    row = history_repository.record("m1", "totally-bogus")
    assert row.status == ProcessingStatus.NEEDS_REVIEW


def test_sync_state_round_trip(history_repository):
    assert history_repository.get_state("last_run_at") is None
    history_repository.set_state("last_run_at", "2026-12-02T00:00:00Z")
    assert history_repository.get_state("last_run_at") == "2026-12-02T00:00:00Z"

    history_repository.set_state("last_run_at", "updated")
    assert history_repository.all_state()["last_run_at"] == "updated"
