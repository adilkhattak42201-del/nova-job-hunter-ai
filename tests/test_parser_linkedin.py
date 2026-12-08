"""Tests for the LinkedIn job-alert parser (HTML and plain-text)."""

from core.models import PLATFORM_LINKEDIN
from core.normalizer import normalize_url
from core.parsers.linkedin import LinkedInJobParser


def _parse(read_fixture, make_email, *, html=None, text=None):
    email = make_email(
        html=read_fixture(html) if html else None,
        text=read_fixture(text) if text else None,
        sender="jobs-listings@linkedin.com",
        subject="Your job alert for Python Developer",
    )
    return LinkedInJobParser().parse(email)


def test_linkedin_html_extracts_two_jobs(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, html="linkedin_alert.html")
    assert len(jobs) == 2
    assert {job.job_title for job in jobs} == {"Senior Python Developer", "Data Engineer"}


def test_linkedin_html_field_extraction(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, html="linkedin_alert.html")
    first = jobs[0]

    assert first.company_name == "TechCorp Solutions Pvt Ltd"
    assert first.location == "Remote, India"
    assert first.source_platform == PLATFORM_LINKEDIN
    assert first.employment_type == "Full-time"
    assert "3912345678" in first.job_url
    assert {"Python", "Django", "PostgreSQL", "AWS"}.issubset(set(first.required_skills))
    assert first.email_subject == "Your job alert for Python Developer"


def test_linkedin_text_extracts_two_jobs(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, text="linkedin_alert.txt")
    assert len(jobs) == 2
    assert {job.job_title for job in jobs} == {"Senior Python Developer", "Data Engineer"}

    data_engineer = next(job for job in jobs if job.job_title == "Data Engineer")
    assert data_engineer.company_name == "DataWorks Inc"
    assert data_engineer.location == "Bangalore, Karnataka, India"


def test_linkedin_html_and_text_yield_same_normalised_urls(read_fixture, make_email):
    html_jobs = _parse(read_fixture, make_email, html="linkedin_alert.html")
    text_jobs = _parse(read_fixture, make_email, text="linkedin_alert.txt")

    html_urls = {normalize_url(job.job_url) for job in html_jobs}
    text_urls = {normalize_url(job.job_url) for job in text_jobs}
    assert html_urls == text_urls
