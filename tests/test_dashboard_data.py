"""Tests for the dashboard data layer (metrics + DataFrames)."""

from __future__ import annotations

from core.models import PLATFORM_INDEED, PLATFORM_LINKEDIN, ParsedJob
from core.status import ProcessingStatus
from dashboard.data import HISTORY_COLUMNS, JOB_COLUMNS, DashboardData


def _make_job(**overrides) -> ParsedJob:
    base = dict(
        job_title="Backend Engineer",
        company_name="TechCorp",
        location="Remote",
        job_url="https://www.linkedin.com/jobs/view/1",
        source_platform=PLATFORM_LINKEDIN,
        parsing_confidence=0.95,
    )
    base.update(overrides)
    return ParsedJob(**base)


def test_metrics_are_computed_from_the_database(session_factory, repository, history_repository):
    repository.save_job(_make_job())
    repository.save_job(
        _make_job(
            job_title="ML Engineer",
            company_name="AI Labs",
            job_url="https://www.indeed.com/viewjob?jk=2",
            source_platform=PLATFORM_INDEED,
            parsing_confidence=0.30,
            validation_issues=["missing_location"],
        )
    )
    repository.save_job(
        _make_job(
            job_title="Data Engineer",
            company_name="DataWorks",
            job_url="https://www.linkedin.com/jobs/view/3",
            parsing_confidence=0.80,
        )
    )

    history_repository.record("m1", ProcessingStatus.SUCCESS)
    history_repository.record("m2", ProcessingStatus.NEEDS_REVIEW)
    history_repository.record("m3", ProcessingStatus.FAILED)
    history_repository.set_state("last_run_at", "2026-12-02T00:00:00+00:00")

    data = DashboardData(session_factory, min_confidence=0.5)
    metrics = data.metrics()

    assert metrics.total_jobs == 3
    assert metrics.linkedin_jobs == 2
    assert metrics.indeed_jobs == 1
    assert metrics.other_jobs == 0
    # Only the low-confidence / flagged job needs review.
    assert metrics.jobs_needing_review == 1
    assert metrics.successfully_processed_emails == 1
    assert metrics.total_emails == 3
    assert metrics.failed_emails == 1
    assert metrics.needs_review_emails == 1
    assert metrics.last_run_at == "2026-12-02T00:00:00+00:00"
    assert metrics.platform_breakdown == {"LinkedIn": 2, "Indeed": 1}


def test_jobs_dataframe_has_expected_columns_and_bands(session_factory, repository):
    repository.save_job(_make_job())
    repository.save_job(
        _make_job(
            job_title="ML Engineer",
            job_url="https://www.indeed.com/viewjob?jk=2",
            source_platform=PLATFORM_INDEED,
            parsing_confidence=0.20,
        )
    )

    frame = DashboardData(session_factory).jobs_dataframe()

    assert list(frame.columns) == JOB_COLUMNS
    assert len(frame) == 2
    bands = dict(zip(frame["Title"], frame["Band"]))
    assert bands["Backend Engineer"] == "high"
    assert bands["ML Engineer"] == "low"


def test_history_dataframe_has_expected_columns(session_factory, history_repository):
    history_repository.record("m1", ProcessingStatus.SUCCESS, job_count=2)
    frame = DashboardData(session_factory).history_dataframe()

    assert list(frame.columns) == HISTORY_COLUMNS
    assert frame.iloc[0]["Status"] == "success"
    assert frame.iloc[0]["Jobs"] == 2


def test_empty_database_returns_zero_metrics(session_factory):
    metrics = DashboardData(session_factory).metrics()
    assert metrics.total_jobs == 0
    assert metrics.successfully_processed_emails == 0
    assert metrics.platform_breakdown == {}
