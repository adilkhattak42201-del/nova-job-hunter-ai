"""Tests for job-field validation and cleaning."""

from core.models import ParsedJob
from core.validation import is_valid_email, is_valid_url, sanitize_text, validate_and_clean


def test_is_valid_url():
    assert is_valid_url("https://www.linkedin.com/jobs/view/1")
    assert is_valid_url("http://example.com/posting/2")
    assert not is_valid_url("")
    assert not is_valid_url("not a url")
    assert not is_valid_url("javascript:alert(1)")
    assert not is_valid_url("ftp://example.com/file")


def test_is_valid_email():
    assert is_valid_email("careers@techcorp.com")
    assert is_valid_email("a.b+tag@sub.domain.io")
    assert not is_valid_email("")
    assert not is_valid_email("not-an-email")
    assert not is_valid_email("missing@tld")


def test_validate_drops_invalid_url_and_email():
    job = ParsedJob(
        job_title="Dev",
        company_name="X",
        location="Y",
        job_url="javascript:alert(1)",
        application_email="bad-email",
    )
    cleaned, issues = validate_and_clean(job)

    assert cleaned.job_url == ""
    assert cleaned.application_email == ""
    assert "invalid_url" in issues
    assert "invalid_application_email" in issues


def test_validate_strips_control_characters():
    job = ParsedJob(job_title="Dev\x00eloper", company_name="A\tB")
    cleaned, _ = validate_and_clean(job)

    assert "\x00" not in cleaned.job_title
    assert cleaned.job_title == "Developer"


def test_validate_records_missing_fields():
    _, issues = validate_and_clean(ParsedJob(job_title="Developer"))

    assert "missing_company" in issues
    assert "missing_location" in issues
    assert "missing_url" in issues


def test_validate_deduplicates_skills():
    job = ParsedJob(job_title="Dev", required_skills=["Python", "Python", "AWS"])
    cleaned, _ = validate_and_clean(job)
    assert cleaned.required_skills == ["Python", "AWS"]


def test_sanitize_text_enforces_limit():
    assert len(sanitize_text("x" * 100, limit=10)) == 10
