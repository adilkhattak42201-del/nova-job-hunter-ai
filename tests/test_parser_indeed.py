"""Tests for the Indeed job-alert parser (HTML and plain-text)."""

from core.models import PLATFORM_INDEED
from core.normalizer import normalize_url
from core.parsers.indeed import IndeedJobParser


def _parse(read_fixture, make_email, *, html=None, text=None):
    email = make_email(
        html=read_fixture(html) if html else None,
        text=read_fixture(text) if text else None,
        sender="alert@indeed.com",
        subject="New jobs for your search: Python Developer",
    )
    return IndeedJobParser().parse(email)


def test_indeed_html_extracts_two_jobs(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, html="indeed_alert.html")
    assert len(jobs) == 2
    assert {job.job_title for job in jobs} == {"Senior Python Developer", "Machine Learning Engineer"}


def test_indeed_html_field_extraction(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, html="indeed_alert.html")
    first = jobs[0]

    assert first.company_name == "TechCorp"
    assert first.location == "Remote"
    assert first.source_platform == PLATFORM_INDEED
    assert first.employment_type == "Full-time"
    assert first.salary == "$120,000 - $150,000 a year"
    assert first.application_email == "careers@techcorp.com"
    assert "abc123def456" in first.job_url
    assert {"FastAPI", "PostgreSQL", "AWS", "Docker"}.issubset(set(first.required_skills))


def test_indeed_html_second_job_salary_and_type(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, html="indeed_alert.html")
    second = jobs[1]

    assert second.company_name == "AI Labs Inc"
    assert second.location == "San Francisco, CA"
    assert second.salary == "$90 - $120 an hour"
    assert second.employment_type == "Contract"
    assert second.application_email == "hiring@ailabs.io"
    assert "Machine Learning" in second.required_skills


def test_indeed_text_extracts_two_jobs(read_fixture, make_email):
    jobs = _parse(read_fixture, make_email, text="indeed_alert.txt")
    assert len(jobs) == 2
    assert {job.job_title for job in jobs} == {"Senior Python Developer", "Machine Learning Engineer"}


def test_indeed_html_and_text_yield_same_normalised_urls(read_fixture, make_email):
    html_jobs = _parse(read_fixture, make_email, html="indeed_alert.html")
    text_jobs = _parse(read_fixture, make_email, text="indeed_alert.txt")

    html_urls = {normalize_url(job.job_url) for job in html_jobs}
    text_urls = {normalize_url(job.job_url) for job in text_jobs}
    assert html_urls == text_urls
