"""Tests for the end-to-end collection pipeline (Gmail mocked)."""

from core.models import RawEmail
from core.pipeline import JobCollectionPipeline


class FakeGmailClient:
    """Gmail client stub returning pre-built emails."""

    def __init__(self, emails):
        self._emails = emails
        self.last_query = None
        self.last_max_results = None

    def fetch_job_emails(self, query, max_results=100):
        self.last_query = query
        self.last_max_results = max_results
        return self._emails


def _sample_emails(read_fixture):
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


def test_pipeline_saves_jobs_from_emails(repository, read_fixture):
    pipeline = JobCollectionPipeline(FakeGmailClient(_sample_emails(read_fixture)), repository)
    summary = pipeline.run(query="test query", max_results=10)

    assert summary.emails_fetched == 2
    assert summary.total_jobs_found == 4
    assert summary.jobs_saved == 4
    assert summary.duplicates_skipped == 0
    assert repository.count() == 4
    assert summary.platform_breakdown == {"LinkedIn": 2, "Indeed": 2}


def test_pipeline_skips_duplicates_on_second_run(repository, read_fixture):
    pipeline = JobCollectionPipeline(FakeGmailClient(_sample_emails(read_fixture)), repository)
    pipeline.run(query="q")
    summary = pipeline.run(query="q")

    assert summary.total_jobs_found == 4
    assert summary.jobs_saved == 0
    assert summary.duplicates_skipped == 4
    assert repository.count() == 4


def test_pipeline_dry_run_does_not_persist(repository, read_fixture):
    pipeline = JobCollectionPipeline(FakeGmailClient(_sample_emails(read_fixture)), repository)
    summary = pipeline.run(query="q", dry_run=True)

    assert summary.total_jobs_found == 4
    assert summary.jobs_saved == 0
    assert repository.count() == 0
    assert len(summary.parsed_jobs) == 4


def test_pipeline_with_empty_inbox(repository):
    pipeline = JobCollectionPipeline(FakeGmailClient([]), repository)
    summary = pipeline.run(query="q")

    assert summary.emails_fetched == 0
    assert summary.total_jobs_found == 0
    assert repository.count() == 0
