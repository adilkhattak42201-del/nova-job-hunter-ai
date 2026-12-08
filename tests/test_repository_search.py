"""Tests for the Milestone 3 repository search + summary queries."""

from __future__ import annotations

from core.models import ParsedJob


def _job(**overrides) -> ParsedJob:
    data = {
        "job_title": "Python Developer",
        "company_name": "TechCorp",
        "location": "Karachi, Pakistan",
        "job_url": "https://example.com/jobs/1",
        "source_platform": "Remotive",
    }
    data.update(overrides)
    return ParsedJob(**data)


def _seed(repository) -> None:
    repository.save_job(
        _job(
            job_title="Senior Python Developer",
            company_name="TechCorp",
            location="Karachi, Pakistan",
            job_url="https://example.com/jobs/1",
            job_category="Python Developer",
            is_remote=True,
            match_score=82.0,
            match_rationale="Strong skill overlap.",
            discovery_source="Remotive",
        )
    )
    repository.save_job(
        _job(
            job_title="Data Analyst",
            company_name="DataWorks",
            location="Lahore, Pakistan",
            job_url="https://example.com/jobs/2",
            job_category="Data Analyst",
            is_remote=False,
            match_score=40.0,
            discovery_source="Arbeitnow",
        )
    )
    repository.save_job(
        _job(
            job_title="Virtual Assistant",
            company_name="Remote Co",
            location="Remote",
            job_url="https://example.com/jobs/3",
            job_category="Virtual Assistant",
            is_remote=True,
            match_score=None,  # not scored
            discovery_source="We Work Remotely",
        )
    )


def test_search_jobs_with_no_filters_returns_everything(repository):
    _seed(repository)
    assert len(repository.search_jobs()) == 3


def test_search_jobs_text_matches_title_company_and_description(repository):
    _seed(repository)
    assert [job.job_title for job in repository.search_jobs(text="Python")] == [
        "Senior Python Developer"
    ]
    assert [job.job_title for job in repository.search_jobs(text="DataWorks")] == [
        "Data Analyst"
    ]


def test_search_jobs_filters_by_category(repository):
    _seed(repository)
    jobs = repository.search_jobs(category="Data Analyst")
    assert len(jobs) == 1
    assert jobs[0].job_title == "Data Analyst"


def test_search_jobs_location_is_substring(repository):
    _seed(repository)
    # "Karachi" must match "Karachi, Pakistan".
    jobs = repository.search_jobs(location="Karachi")
    assert [job.job_title for job in jobs] == ["Senior Python Developer"]


def test_search_jobs_remote_only(repository):
    _seed(repository)
    titles = {job.job_title for job in repository.search_jobs(remote_only=True)}
    assert titles == {"Senior Python Developer", "Virtual Assistant"}


def test_search_jobs_min_match_score_excludes_unscored(repository):
    _seed(repository)
    jobs = repository.search_jobs(min_match_score=50)
    assert [job.job_title for job in jobs] == ["Senior Python Developer"]


def test_search_jobs_by_source(repository):
    _seed(repository)
    jobs = repository.search_jobs(source="Arbeitnow")
    assert [job.job_title for job in jobs] == ["Data Analyst"]


def test_search_jobs_limit(repository):
    _seed(repository)
    assert len(repository.search_jobs(limit=2)) == 2


def test_distinct_categories_and_counts(repository):
    _seed(repository)
    assert repository.distinct_categories() == [
        "Data Analyst",
        "Python Developer",
        "Virtual Assistant",
    ]
    assert repository.category_counts() == {
        "Python Developer": 1,
        "Data Analyst": 1,
        "Virtual Assistant": 1,
    }


def test_remote_and_matched_counts(repository):
    _seed(repository)
    assert repository.remote_count() == 2
    assert repository.matched_count() == 2  # the unscored job is excluded


def test_average_match_score_ignores_unscored(repository):
    _seed(repository)
    # (82 + 40) / 2 = 61
    assert repository.average_match_score() == 61.0


def test_average_match_score_is_zero_when_nothing_scored(repository):
    repository.save_job(_job(job_url="https://example.com/jobs/solo"))
    assert repository.average_match_score() == 0.0
