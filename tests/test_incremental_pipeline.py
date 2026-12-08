"""Tests for incremental sync, processing statuses and failure handling."""

from core.models import RawEmail
from core.pipeline import JobCollectionPipeline
from core.status import ProcessingStatus


class FakeIncrementalGmail:
    """Gmail stub supporting id-based fetching (used by incremental sync)."""

    def __init__(self, emails):
        self._emails = {email.message_id: email for email in emails}

    def list_message_ids(self, query, max_results=100):
        return list(self._emails)[:max_results]

    def fetch_emails_by_ids(self, message_ids):
        emails = [self._emails[mid] for mid in message_ids if mid in self._emails]
        return emails, []

    def get_email(self, message_id):
        return self._emails[message_id]


class FailingGmail:
    """Gmail stub whose message fetches always fail (after retries)."""

    def list_message_ids(self, query, max_results=100):
        return ["m1", "m2"]

    def fetch_emails_by_ids(self, message_ids):
        return [], [(mid, "network unavailable") for mid in message_ids]


def _sample(read_fixture):
    return [
        RawEmail(
            message_id="m1",
            subject="LinkedIn alert",
            sender="jobs-listings@linkedin.com",
            html_body=read_fixture("linkedin_alert.html"),
        ),
        RawEmail(
            message_id="m2",
            subject="Indeed alert",
            sender="alert@indeed.com",
            html_body=read_fixture("indeed_alert.html"),
        ),
    ]


def test_first_run_saves_and_records_history(repository, history_repository, read_fixture):
    pipeline = JobCollectionPipeline(
        FakeIncrementalGmail(_sample(read_fixture)), repository, history_repository
    )
    summary = pipeline.run()

    assert summary.emails_fetched == 2
    assert summary.jobs_saved == 4
    assert history_repository.count() == 2
    assert history_repository.status_counts() == {ProcessingStatus.SUCCESS: 2}


def test_second_run_is_skipped_by_incremental_sync(repository, history_repository, read_fixture):
    pipeline = JobCollectionPipeline(
        FakeIncrementalGmail(_sample(read_fixture)), repository, history_repository
    )
    pipeline.run()
    summary = pipeline.run()

    assert summary.emails_fetched == 0
    assert summary.emails_already_processed == 2
    assert summary.jobs_saved == 0
    assert repository.count() == 4


def test_force_reprocesses_everything(repository, history_repository, read_fixture):
    pipeline = JobCollectionPipeline(
        FakeIncrementalGmail(_sample(read_fixture)), repository, history_repository
    )
    pipeline.run()
    summary = pipeline.run(force=True)

    assert summary.emails_fetched == 2
    assert summary.jobs_saved == 0
    assert summary.duplicates_skipped == 4
    assert repository.count() == 4


def test_email_without_jobs_is_marked_needs_review(repository, history_repository, read_fixture):
    email = RawEmail(
        message_id="plain-1",
        subject="Newsletter",
        sender="news@example.com",
        text_body=read_fixture("newsletter_no_jobs.txt"),
    )
    pipeline = JobCollectionPipeline(
        FakeIncrementalGmail([email]), repository, history_repository
    )
    summary = pipeline.run()

    assert summary.emails_needs_review == 1
    row = history_repository.get("plain-1")
    assert row.status == ProcessingStatus.NEEDS_REVIEW
    assert row.job_count == 0


def test_failed_fetch_is_recorded_and_run_continues(repository, history_repository):
    pipeline = JobCollectionPipeline(FailingGmail(), repository, history_repository)
    summary = pipeline.run()

    assert summary.emails_failed == 2
    assert history_repository.status_counts() == {ProcessingStatus.FAILED: 2}
    row = history_repository.get("m1")
    assert "network unavailable" in (row.error or "")


def test_sync_state_is_persisted_after_run(repository, history_repository, read_fixture):
    pipeline = JobCollectionPipeline(
        FakeIncrementalGmail(_sample(read_fixture)), repository, history_repository
    )
    pipeline.run()

    assert history_repository.get_state("last_run_at") is not None
    assert history_repository.get_state("total_processed") == "2"
