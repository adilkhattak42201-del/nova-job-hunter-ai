"""Tests for the low-level field extractors."""

from core.extractors import (
    clean_text,
    extract_application_email,
    extract_emails,
    extract_employment_type,
    extract_salary,
    html_to_text,
    looks_like_salary,
)
from core.skills import extract_skills


def test_extract_salary_range():
    assert extract_salary("Full-time · $120,000 - $150,000 a year") == "$120,000 - $150,000 a year"


def test_extract_salary_hourly():
    assert extract_salary("Contract · $90 - $120 an hour") == "$90 - $120 an hour"


def test_extract_salary_none():
    assert extract_salary("No compensation listed here") == ""


def test_looks_like_salary():
    assert looks_like_salary("$120,000 a year")
    assert not looks_like_salary("Senior Python Developer")


def test_extract_employment_type():
    assert extract_employment_type("Full-time position") == "Full-time"
    assert extract_employment_type("Contract role") == "Contract"
    assert extract_employment_type("Internship") == "Internship"
    assert extract_employment_type("No type here") == ""


def test_extract_emails_deduplicates():
    assert extract_emails("Apply: a@x.com or a@x.com and b@y.com") == ["a@x.com", "b@y.com"]


def test_extract_application_email_skips_platform_addresses():
    text = "Sent by jobs-listings@linkedin.com. Apply to careers@techcorp.com"
    assert extract_application_email(text) == "careers@techcorp.com"


def test_extract_application_email_none_available():
    assert extract_application_email("Sent by alert@indeed.com") == ""


def test_html_to_text_preserves_content():
    text = html_to_text("<html><body><p>Hello</p><p>World</p></body></html>")
    assert "Hello" in text and "World" in text


def test_clean_text_squashes_whitespace():
    assert clean_text("  a   b\t\tc  ") == "a b c"


def test_extract_skills_from_job_text():
    skills = extract_skills("Senior Python Developer with Django, PostgreSQL and AWS experience")
    assert {"Python", "Django", "PostgreSQL", "AWS"}.issubset(set(skills))


def test_extract_skills_is_boundary_aware():
    assert extract_skills("Experience with C++ and C# required") == ["C++", "C#"]
    assert "Go" not in extract_skills("We go to market quickly")
