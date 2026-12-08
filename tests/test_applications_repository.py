"""Tests for application persistence and duplicate prevention (Milestone 4)."""

from __future__ import annotations

from core.status import ApplicationStatus
from database.applications import ApplicationRecord


def _record(**overrides) -> ApplicationRecord:
    data = {
        "recipient_email": "careers@techcorp.com",
        "job_id": 1,
        "job_title": "Senior Python Developer",
        "company_name": "TechCorp",
        "job_url": "https://example.com/job/1",
        "subject": "Application for Senior Python Developer",
        "body": "Dear Hiring Team, ...",
        "cover_letter": "Dear Hiring Team, ...",
        "cv_filename": "adil_cv.pdf",
        "github_url": "https://github.com/adil",
        "linkedin_url": "https://www.linkedin.com/in/adil",
        "gmail_message_id": "msg-1",
        "gmail_thread_id": "thr-1",
        "status": ApplicationStatus.SENT,
        "engine": "gemini",
    }
    data.update(overrides)
    return ApplicationRecord(**data)


def test_save_persists_all_fields(application_repository):
    row = application_repository.save(_record())

    assert row.id is not None
    stored = application_repository.get(row.id)
    assert stored.recipient_email == "careers@techcorp.com"
    assert stored.job_title == "Senior Python Developer"
    assert stored.company_name == "TechCorp"
    assert stored.gmail_message_id == "msg-1"
    assert stored.cv_filename == "adil_cv.pdf"
    assert stored.github_url == "https://github.com/adil"
    assert stored.linkedin_url == "https://www.linkedin.com/in/adil"
    assert stored.status == ApplicationStatus.SENT
    assert stored.engine == "gemini"
    assert stored.application_date is not None


def test_empty_optional_fields_become_null(application_repository):
    row = application_repository.save(
        _record(job_title="", company_name="", error="", gmail_message_id="")
    )
    stored = application_repository.get(row.id)
    assert stored.job_title is None
    assert stored.company_name is None
    assert stored.error is None
    assert stored.gmail_message_id is None


def test_invalid_status_falls_back_to_failed(application_repository):
    row = application_repository.save(_record(status="bogus"))
    assert row.status == ApplicationStatus.FAILED
    # A failed attempt carries no application_date.
    assert row.application_date is None


def test_has_sent_for_job_is_true_only_after_a_sent_record(application_repository):
    assert application_repository.has_sent_for_job(1) is False

    application_repository.save(_record(status=ApplicationStatus.FAILED))
    assert application_repository.has_sent_for_job(1) is False

    application_repository.save(_record(status=ApplicationStatus.SENT))
    assert application_repository.has_sent_for_job(1) is True


def test_has_sent_for_job_with_no_job_id(application_repository):
    application_repository.save(_record(job_id=None, status=ApplicationStatus.SENT))
    assert application_repository.has_sent_for_job(None) is False


def test_find_sent_for_job_returns_latest(application_repository):
    application_repository.save(_record(gmail_message_id="first"))
    application_repository.save(_record(gmail_message_id="second"))

    found = application_repository.find_sent_for_job(1)
    assert found is not None
    assert found.gmail_message_id == "second"


def test_list_recent_orders_newest_first(application_repository):
    application_repository.save(_record(gmail_message_id="a"))
    application_repository.save(_record(gmail_message_id="b"))

    recent = application_repository.list_recent()
    assert [row.gmail_message_id for row in recent] == ["b", "a"]
    assert len(application_repository.list_recent(limit=1)) == 1


def test_list_for_job_filters_by_job(application_repository):
    application_repository.save(_record(job_id=1))
    application_repository.save(_record(job_id=2))

    assert len(application_repository.list_for_job(1)) == 1
    assert application_repository.list_for_job(1)[0].job_id == 1


def test_counts_and_status_summary(application_repository):
    application_repository.save(_record(status=ApplicationStatus.SENT))
    application_repository.save(_record(status=ApplicationStatus.FAILED))

    assert application_repository.count() == 2
    assert application_repository.sent_count() == 1
    assert application_repository.status_counts() == {"sent": 1, "failed": 1}


def test_applied_job_ids_returns_only_sent(application_repository):
    application_repository.save(_record(job_id=1, status=ApplicationStatus.SENT))
    application_repository.save(_record(job_id=2, status=ApplicationStatus.FAILED))
    application_repository.save(_record(job_id=None, status=ApplicationStatus.SENT))

    assert application_repository.applied_job_ids() == {1}
