"""Tests for SQLite persistence through the repository layer."""

from datetime import datetime, timezone

from core.models import ParsedJob


def _full_job(**overrides) -> ParsedJob:
    data = {
        "job_title": "Senior Python Developer",
        "company_name": "TechCorp",
        "location": "Remote",
        "job_description": "Build scalable services",
        "job_url": "https://www.indeed.com/viewjob?jk=abc123",
        "application_email": "careers@techcorp.com",
        "required_skills": ["Python", "AWS"],
        "salary": "$120,000 a year",
        "employment_type": "Full-time",
        "source_platform": "Indeed",
        "email_date": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "gmail_message_id": "m1",
        "email_subject": "New jobs for your search",
        "email_sender": "alert@indeed.com",
    }
    data.update(overrides)
    return ParsedJob(**data)


def test_save_and_retrieve_all_fields(repository):
    result = repository.save_job(_full_job())
    assert result.saved is True
    assert result.job_id is not None

    stored = repository.all_jobs()[0]
    assert stored.job_title == "Senior Python Developer"
    assert stored.company_name == "TechCorp"
    assert stored.location == "Remote"
    assert stored.job_description == "Build scalable services"
    assert stored.application_email == "careers@techcorp.com"
    assert stored.salary == "$120,000 a year"
    assert stored.employment_type == "Full-time"
    assert stored.source_platform == "Indeed"
    assert stored.gmail_message_id == "m1"
    assert stored.email_date is not None


def test_required_skills_json_round_trip(repository):
    repository.save_job(_full_job(required_skills=["Python", "Django", "AWS"]))
    stored = repository.all_jobs()[0]
    assert stored.skills_list == ["Python", "Django", "AWS"]
    assert stored.to_dict()["required_skills"] == ["Python", "Django", "AWS"]


def test_count_and_platform_counts(repository):
    repository.save_job(_full_job(job_url="https://www.indeed.com/viewjob?jk=1", source_platform="Indeed"))
    repository.save_job(
        _full_job(
            job_title="Data Engineer",
            job_url="https://www.linkedin.com/jobs/view/2",
            source_platform="LinkedIn",
        )
    )
    assert repository.count() == 2
    assert repository.platform_counts() == {"Indeed": 1, "LinkedIn": 1}


def test_save_many_returns_summary(repository):
    jobs = [
        _full_job(job_url="https://www.indeed.com/viewjob?jk=1"),
        _full_job(job_url="https://www.indeed.com/viewjob?jk=1"),  # duplicate
        _full_job(job_title="Data Engineer", job_url="https://www.indeed.com/viewjob?jk=2"),
    ]
    summary = repository.save_many(jobs)
    assert summary.total == 3
    assert summary.created == 2
    assert summary.duplicates == 1
    assert len(summary.saved_job_ids) == 2


def test_meaningless_job_is_skipped(repository):
    result = repository.save_job(ParsedJob())
    assert result.saved is False
    assert result.reason == "skipped"
    assert repository.count() == 0


def test_unavailable_fields_are_stored_as_null(repository):
    repository.save_job(
        ParsedJob(
            job_title="Only A Title",
            source_platform="Indeed",
            job_url="https://www.indeed.com/viewjob?jk=nulls",
        )
    )
    stored = repository.all_jobs()[0]

    assert stored.job_title == "Only A Title"
    assert stored.company_name is None
    assert stored.location is None
    assert stored.salary is None
    assert stored.application_email is None
    assert stored.required_skills is None
    assert stored.skills_list == []


def test_confidence_and_validation_issues_are_persisted(repository):
    job = ParsedJob(
        job_title="Dev",
        source_platform="Indeed",
        job_url="https://www.indeed.com/viewjob?jk=meta",
        parsing_confidence=0.55,
        validation_issues=["missing_company", "missing_location"],
    )
    repository.save_job(job)
    stored = repository.all_jobs()[0]

    assert stored.parsing_confidence == 0.55
    assert stored.validation_issue_list == ["missing_company", "missing_location"]
