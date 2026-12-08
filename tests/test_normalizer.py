"""Tests for URL / field normalisation used in duplicate detection."""

from core.normalizer import (
    compute_dedup_keys,
    normalize_company,
    normalize_location,
    normalize_title,
    normalize_url,
)


def test_normalize_linkedin_url_strips_tracking():
    raw = "https://www.linkedin.com/comm/jobs/view/3912345678/?trackingId=abc&refId=xyz&midToken=AQF"
    assert normalize_url(raw) == "https://www.linkedin.com/jobs/view/3912345678"


def test_normalize_linkedin_url_with_and_without_prefix_are_equal():
    a = normalize_url("https://www.linkedin.com/jobs/view/3912345678")
    b = normalize_url("https://www.linkedin.com/comm/jobs/view/3912345678/?trackingId=zzz")
    assert a == b


def test_normalize_indeed_url_keeps_only_job_key():
    raw = "https://www.indeed.com/viewjob?jk=abc123def456&from=serp&utm_source=email"
    assert normalize_url(raw) == "https://www.indeed.com/viewjob?jk=abc123def456"


def test_normalize_generic_url_drops_query_and_fragment():
    raw = "https://Example.com/jobs/42/?utm_source=news#apply"
    assert normalize_url(raw) == "https://example.com/jobs/42"


def test_normalize_empty_url():
    assert normalize_url("") == ""


def test_normalize_company_removes_legal_suffixes():
    assert normalize_company("TechCorp Solutions Pvt Ltd") == "techcorp solutions"
    assert normalize_company("DataWorks, Inc.") == "dataworks"
    assert normalize_company("Acme LLC") == "acme"


def test_normalize_title_removes_punctuation_and_parentheticals():
    assert normalize_title("Senior Python Developer (Remote)") == "senior python developer"
    assert normalize_title("C++ / C# Engineer") == "c++ c# engineer"


def test_normalize_location():
    assert normalize_location("Bangalore, Karnataka, India") == "bangalore, karnataka, india"


def test_compute_dedup_keys_uses_url_and_company_title():
    keys = compute_dedup_keys(
        job_url="https://www.linkedin.com/comm/jobs/view/3912345678/?trackingId=x",
        company_name="TechCorp Solutions Pvt Ltd",
        job_title="Senior Python Developer",
        location="Remote, India",
    )
    assert keys.dedup_url == "https://www.linkedin.com/jobs/view/3912345678"
    assert keys.dedup_ctl == "techcorp solutions|senior python developer|remote, india"


def test_compute_dedup_keys_without_url_has_no_url_key():
    keys = compute_dedup_keys(company_name="Acme", job_title="Engineer", location="NYC")
    assert keys.dedup_url is None
    assert keys.dedup_ctl == "acme|engineer|nyc"


def test_compute_dedup_keys_without_company_or_title_has_no_ctl_key():
    keys = compute_dedup_keys(job_url="https://example.com/job/1")
    assert keys.dedup_ctl is None
