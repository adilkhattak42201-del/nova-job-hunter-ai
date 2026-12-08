"""Tests for duplicate detection in the repository layer."""

from core.models import ParsedJob


def _job(**overrides) -> ParsedJob:
    data = {
        "job_title": "Senior Python Developer",
        "company_name": "TechCorp Solutions Pvt Ltd",
        "location": "Remote, India",
        "source_platform": "LinkedIn",
    }
    data.update(overrides)
    return ParsedJob(**data)


def test_same_url_with_different_tracking_is_duplicate(repository):
    first = repository.save_job(
        _job(job_url="https://www.linkedin.com/comm/jobs/view/3912345678/?trackingId=aaa")
    )
    second = repository.save_job(
        _job(job_url="https://www.linkedin.com/jobs/view/3912345678/?trackingId=bbb&refId=ccc")
    )

    assert first.saved is True
    assert second.saved is False
    assert second.reason == "duplicate"
    assert second.matched_on == "url"
    assert repository.count() == 1


def test_same_company_title_location_is_duplicate(repository):
    first = repository.save_job(_job(job_url="https://jobs.example.com/posting/1"))
    second = repository.save_job(_job(job_url="https://jobs.example.com/posting/2"))

    assert first.saved is True
    assert second.saved is False
    assert second.reason == "duplicate"
    assert second.matched_on == "company+title"
    assert repository.count() == 1


def test_distinct_jobs_are_stored_separately(repository):
    repository.save_job(_job(job_url="https://jobs.example.com/posting/1"))
    repository.save_job(_job(job_title="Data Engineer", job_url="https://jobs.example.com/posting/3"))
    assert repository.count() == 2


def test_company_name_normalisation_detects_duplicate(repository):
    repository.save_job(
        _job(company_name="TechCorp Solutions Pvt Ltd", job_url="https://a.example.com/1")
    )
    duplicate = repository.save_job(
        _job(company_name="TECHCORP SOLUTIONS", job_url="https://a.example.com/2")
    )
    assert duplicate.saved is False
    assert duplicate.matched_on == "company+title"


def test_same_job_from_different_platforms_is_duplicate(repository):
    # LinkedIn version of a job...
    first = repository.save_job(
        _job(source_platform="LinkedIn", job_url="https://www.linkedin.com/jobs/view/555")
    )
    # ...and the Indeed version with the same company/title/location.
    second = repository.save_job(
        _job(
            source_platform="Indeed",
            company_name="TechCorp Solutions Pvt Ltd",
            job_url="https://www.indeed.com/viewjob?jk=xyz",
        )
    )
    assert first.saved is True
    assert second.saved is False
