"""Tests for job categorisation, remote detection and location matching."""

from __future__ import annotations

from core.categories import (
    ALL_CATEGORIES,
    CATEGORY_OTHER,
    detect_category,
    is_remote_job,
    location_tokens,
    matches_location,
)


def test_detect_category_prefers_title_keywords():
    assert detect_category("Senior Python Developer", "some description", []) == "Python Developer"


def test_detect_category_uses_body_when_title_is_blank():
    assert detect_category("", "We are hiring a Data Analyst for dashboards", []) == "Data Analyst"


def test_detect_category_handles_all_example_titles():
    assert detect_category("AI Developer / Machine Learning Engineer", "") == "AI / ML Engineer"
    assert detect_category("n8n Automation Specialist", "") == "n8n Automation"
    assert detect_category("Virtual Assistant", "") == "Virtual Assistant"


def test_detect_category_falls_back_to_other():
    assert detect_category("Chief Happiness Officer", "spread joy", []) == CATEGORY_OTHER


def test_detect_category_empty_text_is_other():
    assert detect_category("", "", []) == CATEGORY_OTHER


def test_all_categories_contains_other_and_is_unique():
    assert CATEGORY_OTHER in ALL_CATEGORIES
    assert len(ALL_CATEGORIES) == len(set(ALL_CATEGORIES))


def test_is_remote_job_detects_signals():
    assert is_remote_job("Remote", "", "") is True
    assert is_remote_job("", "Remote Backend Engineer", "") is True
    assert is_remote_job("Anywhere in the world", "", "") is True
    assert is_remote_job("", "", "This is a fully remote role", []) is True


def test_is_remote_job_on_site_is_false():
    assert is_remote_job("Karachi, Pakistan", "Python Developer", "On-site office role") is False
    assert is_remote_job("", "", "") is False


def test_location_tokens_filters_short_fragments():
    assert location_tokens("Karachi, Pakistan") == ["karachi", "pakistan"]
    assert location_tokens("NY") == []
    assert location_tokens("") == []


def test_matches_location_token_substring():
    assert matches_location("Karachi, Pakistan", "Karachi, Pakistan") is True
    assert matches_location("Karachi, Sindh", "Karachi, Pakistan") is True
    assert matches_location("Lahore, Pakistan", "Karachi, Pakistan") is True  # shares "pakistan"
    assert matches_location("Berlin, Germany", "Karachi, Pakistan") is False


def test_matches_location_empty_target_matches_everything():
    assert matches_location("Anywhere", "") is True
