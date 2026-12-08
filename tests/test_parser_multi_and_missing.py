"""Tests for multi-job emails, missing information and platform detection."""

from core.models import PLATFORM_INDEED, PLATFORM_LINKEDIN, PLATFORM_UNKNOWN
from core.parser import EmailParser


def test_multiple_jobs_in_one_html_email(read_fixture, make_email):
    email = make_email(
        html=read_fixture("linkedin_multi.html"),
        sender="jobs-listings@linkedin.com",
        subject="Top job picks for you",
    )
    platform, jobs = EmailParser().parse_email(email)

    assert platform == PLATFORM_LINKEDIN
    assert len(jobs) == 3
    assert {job.job_title for job in jobs} == {
        "Backend Engineer (Python)",
        "Frontend Developer",
        "DevOps Engineer",
    }
    devops = next(job for job in jobs if job.job_title == "DevOps Engineer")
    assert devops.company_name == "CloudNine Ltd"
    assert devops.location == "London, UK"
    assert {"Terraform", "Docker", "Kubernetes", "Azure"}.issubset(set(devops.required_skills))


def test_missing_information_is_tolerated(read_fixture, make_email):
    email = make_email(
        text=read_fixture("indeed_missing_info.txt"),
        sender="alert@indeed.com",
        subject="Recommended jobs",
    )
    platform, jobs = EmailParser().parse_email(email)

    assert platform == PLATFORM_INDEED
    assert len(jobs) == 1
    job = jobs[0]
    assert job.job_title == "Software Engineer"
    assert job.company_name == "Innerworks"
    assert job.location == ""
    assert job.salary == ""
    assert job.employment_type == ""
    assert job.application_email == ""
    assert "missing0001" in job.job_url


def test_detect_platform_from_sender(make_email):
    parser = EmailParser()
    assert parser.detect_platform(make_email(sender="x@linkedin.com")) == PLATFORM_LINKEDIN
    assert parser.detect_platform(make_email(sender="x@indeed.com")) == PLATFORM_INDEED
    assert parser.detect_platform(make_email(sender="person@example.org")) == PLATFORM_UNKNOWN


def test_detect_platform_from_body_links(make_email):
    parser = EmailParser()
    email = make_email(
        sender="no-reply@mailer.example",
        html='<a href="https://www.linkedin.com/jobs/view/123">x</a>',
    )
    assert parser.detect_platform(email) == PLATFORM_LINKEDIN


def test_unknown_platform_returns_no_jobs(make_email):
    email = make_email(sender="random@example.org", text="Just a normal email")
    platform, jobs = EmailParser().parse_email(email)
    assert platform == PLATFORM_UNKNOWN
    assert jobs == []
