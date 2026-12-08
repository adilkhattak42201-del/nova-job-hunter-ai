"""Tests for the discovery layer: base, RSS, API providers and the service."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.cv import CvProfile
from core.matcher import JobMatcher
from discovery.api_providers import (
    ArbeitnowProvider,
    RemoteOkProvider,
    RemotiveProvider,
)
from discovery.base import (
    DiscoveryError,
    DiscoveryQuery,
    JobPosting,
    JobProvider,
    posting_matches,
)
from discovery.rss_provider import RssJobProvider, split_title_company
from discovery.service import DiscoveryService, build_default_providers

# --------------------------------------------------------------------------- #
# Fake HTTP plumbing
# --------------------------------------------------------------------------- #
class _FakeResponse:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self._status = status_code

    def get(self, url, params=None, headers=None, timeout=None):  # noqa: A002
        return _FakeResponse(self._payload, self._status)


class _FakeProvider(JobProvider):
    def __init__(self, name: str, postings=None, error: str | None = None) -> None:
        self.name = name
        self._postings = postings or []
        self._error = error

    def search(self, query: DiscoveryQuery) -> list[JobPosting]:
        if self._error:
            raise DiscoveryError(self._error)
        return list(self._postings)


def _posting(
    *,
    title: str = "Python Developer",
    url: str = "https://example.com/1",
    company: str = "Acme",
    location: str = "Karachi, Pakistan",
    remote: bool = True,
    **overrides,
) -> JobPosting:
    return JobPosting(
        title=title,
        company=company,
        location=location,
        description="Python Django AWS",
        url=url,
        skills=["Python", "Django", "AWS"],
        source="FakeBoard",
        is_remote=remote,
        **overrides,
    )


# --------------------------------------------------------------------------- #
# base
# --------------------------------------------------------------------------- #
def test_query_keywords_lowercases_and_filters():
    assert DiscoveryQuery(title="Senior Python Developer!").keywords() == [
        "senior",
        "python",
        "developer",
    ]


def test_job_posting_is_meaningful():
    assert JobPosting().is_meaningful() is False
    assert JobPosting(title="Engineer").is_meaningful() is True
    assert JobPosting(url="https://x").is_meaningful() is True


def test_posting_matches_title_and_remote():
    query = DiscoveryQuery(title="Python Developer", location="", remote=True)
    assert posting_matches(_posting(), query) is True
    onsite = _posting(title="Accountant", url="https://x/9", company="Bean",
                      location="Karachi, Pakistan", remote=False)
    assert posting_matches(onsite, query) is False


def test_posting_matches_location_filter():
    query = DiscoveryQuery(title="", location="Karachi, Pakistan")
    assert posting_matches(_posting(location="Karachi, Sindh", remote=False), query) is True
    assert posting_matches(_posting(location="Berlin, Germany", remote=False), query) is False
    assert posting_matches(_posting(location="Remote", remote=True), query) is False


# --------------------------------------------------------------------------- #
# RSS provider
# --------------------------------------------------------------------------- #
def test_split_title_company_variants():
    assert split_title_company("Acme Corp: Senior Python Developer") == (
        "Senior Python Developer",
        "Acme Corp",
    )
    assert split_title_company("Senior Python Developer at Acme Corp") == (
        "Senior Python Developer",
        "Acme Corp",
    )
    assert split_title_company("Just A Title") == ("Just A Title", "")


def test_rss_provider_parses_entries():
    entry = {
        "title": "Acme Corp: Senior Python Developer",
        "summary": "<p>We need Python and Django. Salary $120,000 - $150,000 a year.</p>",
        "link": "https://example.com/jobs/1",
        "tags": [SimpleNamespace(term="Python")],
        "published_parsed": (2026, 11, 1, 10, 0, 0, 0, 0, 0),
    }
    feed = SimpleNamespace(entries=[entry])
    provider = RssJobProvider("TestFeed", "http://feed", default_remote=False)

    postings = provider.postings_from_feed(feed)

    assert len(postings) == 1
    posting = postings[0]
    assert posting.title == "Senior Python Developer"
    assert posting.company == "Acme Corp"
    assert posting.url == "https://example.com/jobs/1"
    assert "Python" in posting.skills
    assert posting.salary  # a salary line was detected
    assert posting.source == "TestFeed"


# --------------------------------------------------------------------------- #
# API providers
# --------------------------------------------------------------------------- #
def test_remotive_provider_maps_payload():
    payload = {
        "jobs": [
            {
                "title": "Senior Python Developer",
                "company_name": "Acme",
                "candidate_required_location": "Remote",
                "url": "https://remotive.com/job/1",
                "description": "<p>Python Django AWS</p>",
                "job_type": "full_time",
                "publication_date": "2026-11-01T10:00:00Z",
                "tags": ["python", "django"],
                "salary": "$120,000",
            }
        ]
    }
    provider = RemotiveProvider(session=_FakeSession(payload))
    postings = provider.search(DiscoveryQuery(title="Python Developer", location="", limit=10))

    assert len(postings) == 1
    assert postings[0].title == "Senior Python Developer"
    assert postings[0].company == "Acme"
    assert postings[0].salary == "$120,000"
    assert postings[0].is_remote is True
    assert postings[0].source == "Remotive"


def test_arbeitnow_provider_maps_payload():
    payload = {
        "data": [
            {
                "title": "Data Analyst",
                "company_name": "DataCo",
                "location": "Berlin",
                "url": "https://arbeitnow.com/jobs/1",
                "description": "SQL and Excel",
                "tags": ["sql"],
                "job_types": ["full-time"],
                "remote": False,
                "created_at": 1_700_000_000,
            }
        ]
    }
    provider = ArbeitnowProvider(session=_FakeSession(payload))
    postings = provider.search(DiscoveryQuery(title="Data Analyst", location=""))

    assert len(postings) == 1
    assert postings[0].title == "Data Analyst"
    assert postings[0].employment_type == "full-time"
    assert postings[0].source == "Arbeitnow"


def test_remoteok_provider_skips_legal_notice():
    payload = [
        {"legal": "please link back"},
        {
            "position": "DevOps Engineer",
            "company": "CloudInc",
            "location": "",
            "url": "https://remoteok.com/1",
            "description": "Kubernetes Docker AWS",
            "tags": ["kubernetes"],
            "salary_min": 90_000,
            "salary_max": 120_000,
            "date": "2026-11-01T00:00:00Z",
        },
    ]
    provider = RemoteOkProvider(session=_FakeSession(payload))
    postings = provider.search(DiscoveryQuery(title="DevOps Engineer", location=""))

    assert len(postings) == 1
    assert postings[0].title == "DevOps Engineer"
    assert "USD 90,000" in postings[0].salary


def test_api_provider_raises_on_http_error():
    provider = RemotiveProvider(session=_FakeSession({"jobs": []}, status_code=500))
    with pytest.raises(DiscoveryError):
        provider.search(DiscoveryQuery(title="Python"))


# --------------------------------------------------------------------------- #
# service
# --------------------------------------------------------------------------- #
def test_build_default_providers_registry():
    providers = build_default_providers()
    # GitHub issue/discussion search is intentionally excluded: issues are not jobs.
    # Karachi-only mode: no foreign/remote-only discovery boards by default.
    assert providers == {}


def test_service_persists_and_dedups_across_providers(repository):
    p1 = _FakeProvider("BoardA", [_posting(url="https://example.com/1")])
    p2 = _FakeProvider("BoardB", [_posting(url="https://example.com/1")])  # same URL
    service = DiscoveryService(repository, providers={"BoardA": p1, "BoardB": p2})

    summary = service.search(DiscoveryQuery(title="Python Developer", location=""))

    assert summary.jobs_saved == 1
    assert summary.duplicates_skipped == 1
    assert repository.count() == 1


def test_service_isolates_a_failing_provider(repository):
    good = _FakeProvider("Good", [_posting(url="https://example.com/2")])
    bad = _FakeProvider("Bad", error="network down")
    service = DiscoveryService(repository, providers={"Good": good, "Bad": bad})

    summary = service.search(DiscoveryQuery(title=""))

    assert summary.jobs_saved == 1
    assert summary.providers_ok == 1
    assert summary.providers_total == 2
    assert any("network down" in error for error in summary.errors)


def test_service_scores_and_categorises(repository):
    matcher = JobMatcher(
        CvProfile(text="python django aws", skills=["Python", "Django", "AWS"], word_count=3)
    )
    provider = _FakeProvider("BoardA", [_posting(url="https://example.com/3")])
    service = DiscoveryService(repository, providers={"BoardA": provider}, matcher=matcher)

    summary = service.search(DiscoveryQuery(title="Python Developer"))

    assert summary.jobs_scored == 1
    job = repository.all_jobs()[0]
    assert job.match_score is not None
    assert job.job_category == "Python Developer"
    assert job.is_remote is True
    assert job.discovery_source == "FakeBoard"


def test_service_without_matcher_leaves_score_empty(repository):
    provider = _FakeProvider("BoardA", [_posting(url="https://example.com/4")])
    service = DiscoveryService(repository, providers={"BoardA": provider})

    summary = service.search(DiscoveryQuery(title="Python Developer"))

    assert summary.jobs_scored == 0
    assert repository.all_jobs()[0].match_score is None
