"""Tests for parsing-confidence scoring."""

from core.confidence import confidence_band, compute_confidence
from core.models import ParsedJob


def _full_job() -> ParsedJob:
    return ParsedJob(
        job_title="Senior Python Developer",
        company_name="TechCorp",
        location="Remote",
        job_url="https://www.indeed.com/viewjob?jk=abc",
        source_platform="Indeed",
        job_description="Build and maintain scalable backend services for our platform.",
        required_skills=["Python", "AWS"],
        salary="$120,000 a year",
        employment_type="Full-time",
    )


def test_complete_job_scores_one():
    score = compute_confidence(_full_job())
    assert score == 1.0
    assert confidence_band(score) == "high"


def test_title_only_job_scores_low():
    job = ParsedJob(job_title="Developer")
    score = compute_confidence(job)
    assert score == 0.2
    assert confidence_band(score) == "low"


def test_unknown_platform_is_not_credited():
    with_platform = ParsedJob(job_title="Dev", source_platform="Indeed")
    without_platform = ParsedJob(job_title="Dev", source_platform="Unknown")

    assert compute_confidence(with_platform) > compute_confidence(without_platform)
    assert compute_confidence(without_platform) == 0.2


def test_short_description_is_not_credited():
    short = ParsedJob(job_title="Dev", job_description="hi")
    long = ParsedJob(job_title="Dev", job_description="x" * 60)
    assert compute_confidence(long) > compute_confidence(short)


def test_confidence_band_thresholds():
    assert confidence_band(0.9) == "high"
    assert confidence_band(0.6) == "medium"
    assert confidence_band(0.3) == "low"
