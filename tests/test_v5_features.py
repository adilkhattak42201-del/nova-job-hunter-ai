"""Tests for the v5 autonomous job-hunter features.

Covers WhatsApp parsing, strict location filtering, the 80% auto-apply rule,
the approval queue, the NOVA assistant and the data-cleanup helpers.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.agent_chat import AgentAssistant
from core.auto_apply import AutoApplyEngine
from core.categories import is_allowed_location
from core.models import ParsedJob
from core.whatsapp_parser import WhatsAppParser, build_share_text
from database.applications import ApplicationRecord, ApplicationRepository
from database.approvals import ApprovalRepository
from database.history import EmailHistoryRepository
from database.notifications import NotificationRepository
from database.repository import JobRepository

# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #
@pytest.fixture
def jobs_repository(session_factory) -> JobRepository:
    return JobRepository(session_factory)


@pytest.fixture
def applications_repository(session_factory) -> ApplicationRepository:
    return ApplicationRepository(session_factory)


@pytest.fixture
def approvals_repository(session_factory) -> ApprovalRepository:
    return ApprovalRepository(session_factory)


@pytest.fixture
def notifications_repository(session_factory) -> NotificationRepository:
    return NotificationRepository(session_factory)


def _job(**overrides) -> ParsedJob:
    values = dict(
        job_title="Python Developer",
        company_name="Acme",
        location="Karachi, Pakistan",
        job_description="Build Python services. Send CV to hr@acme.com",
        application_email="hr@acme.com",
        job_category="Python Developer",
        is_remote=False,
        audience="self",
        match_score=90,
    )
    values.update(overrides)
    return ParsedJob(**values)


class _FakeRecord:
    recipient_email = "hr@acme.com"
    gmail_message_id = "gmail-1"


class _FakeService:
    def __init__(self) -> None:
        self.sent: list[bool] = []

    def build_preview(self, job):
        return SimpleNamespace(manual_apply_required=not bool(job.application_email))

    def send(self, preview, approved=False, auto=False):
        assert approved is True
        self.sent.append(auto)
        return _FakeRecord()


def _engine(
    jobs,
    applications,
    approvals,
    notifications,
    *,
    service=None,
    auto_apply=True,
    threshold=80.0,
):
    settings = SimpleNamespace(
        auto_apply_enabled=auto_apply,
        auto_apply_threshold=threshold,
        strict_location_filter=True,
        applicant_name="Muhammad Adil",
        notify_email_enabled=False,
    )
    return AutoApplyEngine(
        jobs,
        applications,
        approvals,
        notifications,
        settings=settings,
        matcher=SimpleNamespace(cv_loaded=False),
        application_service=service,
    )


# --------------------------------------------------------------------------- #
# WhatsApp parsing
# --------------------------------------------------------------------------- #
def test_whatsapp_parser_extracts_job_fields():
    text = (
        "[12/04/26, 3:45 PM] Ali: Hiring Python Developer at Acme Karachi. "
        "Salary PKR 150,000. Send CV to hr@acme.com\n"
        "[12/04/26, 3:46 PM] Sara: Good morning everyone\n"
    )
    jobs = WhatsAppParser().parse_text(text)

    assert len(jobs) == 1
    job = jobs[0]
    assert job.job_title == "Python Developer"
    assert job.company_name == "Acme"
    assert job.location == "Karachi"
    assert job.application_email == "hr@acme.com"
    assert job.audience == "self"


def test_whatsapp_parser_marks_others_roles_as_other_audience():
    text = (
        "[12/04/26, 3:47 PM] Bilal: We are looking for an Office Boy in Karachi. "
        "Contact 03001234567\n"
    )
    jobs = WhatsAppParser().parse_text(text)

    assert len(jobs) == 1
    assert jobs[0].job_title == "Office Boy"
    assert jobs[0].job_category == "Office Boy"
    assert jobs[0].audience == "other"


def test_whatsapp_parser_ignores_chatter():
    text = "[12/04/26, 3:50 PM] Ali: Thanks bhai, kal milte hain\n"
    assert WhatsAppParser().parse_text(text) == []


def test_build_share_text_includes_core_details():
    text = build_share_text(_job(job_url="https://example.com/job"))
    assert "Python Developer" in text
    assert "Acme" in text
    assert "Karachi" in text
    assert "hr@acme.com" in text
    assert "https://example.com/job" in text


# --------------------------------------------------------------------------- #
# Strict Karachi / Pakistan / Remote filtering
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("location", "remote", "expected"),
    [
        ("Karachi, Pakistan", False, True),
        ("Karachi (Remote)", True, True),
        ("Lahore", False, False),
        ("Remote", True, False),
        ("London, UK", False, False),
        ("Berlin, Germany", False, False),
        ("San Francisco, CA", False, False),
        ("", False, False),  # unknown locations are rejected in Karachi-only mode
    ],
)
def test_strict_location_rule(location, remote, expected):
    assert is_allowed_location(location, is_remote=remote, strict=True) is expected


def test_non_strict_location_allows_everything():
    assert is_allowed_location("London, UK", strict=False) is True


# --------------------------------------------------------------------------- #
# Auto-apply / approval queue
# --------------------------------------------------------------------------- #
def test_auto_apply_sends_high_match_and_queues_low_match(
    jobs_repository, applications_repository, approvals_repository, notifications_repository
):
    high = jobs_repository.save_job(_job()).job_id
    review = jobs_repository.save_job(
        _job(job_title="Junior Developer", company_name="Beta", match_score=75)
    ).job_id
    ignored = jobs_repository.save_job(
        _job(job_title="Intern", company_name="GammaCo", match_score=55)
    ).job_id
    other = jobs_repository.save_job(
        _job(job_title="Driver", company_name="Gamma", audience="other", match_score=99)
    ).job_id
    foreign = jobs_repository.save_job(
        _job(job_title="Backend Engineer", company_name="Delta", location="London, UK", match_score=95)
    ).job_id

    service = _FakeService()
    summary = _engine(
        jobs_repository,
        applications_repository,
        approvals_repository,
        notifications_repository,
        service=service,
    ).process(audience="self", allow_auto=True)

    # Core 80%+ with valid email auto-applies. 70-79% goes to pending.
    # Non-core/other jobs (Driver etc.) go to Jobs for Others only (no pending popup).
    assert summary.auto_applied == 1
    assert summary.pending_approvals == 1
    assert summary.ignored == 1
    assert service.sent == [True]

    pending = approvals_repository.list_pending()
    pending_ids = {request.job_id for request in pending}
    assert high not in pending_ids  # already auto-applied
    assert review in pending_ids
    assert other not in pending_ids
    reasons = {request.job_id: request.reason for request in pending}
    assert reasons[review] == "low_match"


def test_auto_apply_disabled_queues_high_match(
    jobs_repository, applications_repository, approvals_repository, notifications_repository
):
    job_id = jobs_repository.save_job(_job(match_score=95)).job_id
    summary = _engine(
        jobs_repository,
        applications_repository,
        approvals_repository,
        notifications_repository,
        auto_apply=False,
    ).process()

    assert summary.auto_applied == 0
    assert summary.pending_approvals == 1
    req = approvals_repository.list_pending()[0]
    assert req.job_id == job_id
    assert req.reason in {"ready_80_email", "auto_disabled"}


def test_approve_and_reject_update_the_queue(
    jobs_repository, applications_repository, approvals_repository, notifications_repository
):
    approved_job = jobs_repository.save_job(_job(match_score=82)).job_id
    rejected_job = jobs_repository.save_job(
        _job(job_title="Data Analyst", company_name="Beta", match_score=75)
    ).job_id
    service = _FakeService()
    engine = _engine(
        jobs_repository,
        applications_repository,
        approvals_repository,
        notifications_repository,
        service=service,
    )
    engine.process()

    # 80%+ core job with valid email auto-applies during process().
    assert service.sent == [True]
    engine.reject(rejected_job)

    pending_ids = {r.job_id for r in approvals_repository.list_pending()}
    assert approved_job not in pending_ids
    assert rejected_job not in pending_ids


def test_no_email_high_match_is_manual_not_auto(
    jobs_repository, applications_repository, approvals_repository, notifications_repository
):
    job_id = jobs_repository.save_job(
        _job(application_email="", job_description="Great role, apply on the website.")
    ).job_id
    service = _FakeService()
    summary = _engine(
        jobs_repository,
        applications_repository,
        approvals_repository,
        notifications_repository,
        service=service,
    ).process()

    assert summary.auto_applied == 0
    assert summary.manual_required == 1
    assert summary.manual_job_ids == [job_id]
    # 80%+ no-email is Ready for Approval (manual/form), not auto-sent.
    pending = approvals_repository.list_pending()
    assert len(pending) == 1
    assert pending[0].job_id == job_id
    assert pending[0].reason == "ready_80_manual"
    assert service.sent == []


# --------------------------------------------------------------------------- #
# Assistant
# --------------------------------------------------------------------------- #
def test_assistant_answers_live_statistics():
    assistant = AgentAssistant(agent_name="NOVA")
    context = {
        "today_jobs": 4,
        "total_jobs": 12,
        "total_applications": 7,
        "auto_applied": 5,
        "pending_approvals": 2,
        "responses": 1,
        "threshold": 80,
    }

    today = assistant.reply("aaj kitni jobs aayi?", context)
    assert "4" in today.text

    applied = assistant.reply("kitne apply kiye?", context)
    assert "7" in applied.text
    assert "5" in applied.text


def test_assistant_accepts_on_off_commands():
    assistant = AgentAssistant()
    assert assistant.reply("monitoring on karo", {}).action == "start_monitoring"
    assert assistant.reply("monitoring band karo", {}).action == "stop_monitoring"


# --------------------------------------------------------------------------- #
# Cleanup helpers
# --------------------------------------------------------------------------- #
def test_clear_jobs_and_approvals(
    jobs_repository, approvals_repository, session_factory
):
    job_id = jobs_repository.save_job(_job()).job_id
    approvals_repository.get_or_create_pending(job_id, match_score=50)

    assert jobs_repository.clear_jobs() == 1
    assert jobs_repository.count() == 0
    assert approvals_repository.delete_for_jobs([job_id]) == 1
    assert approvals_repository.list_pending() == []


def test_clear_jobs_by_audience(jobs_repository):
    jobs_repository.save_job(_job())
    jobs_repository.save_job(_job(job_title="Driver", company_name="Beta", audience="other"))

    assert jobs_repository.clear_jobs(audience="other") == 1
    remaining = jobs_repository.all_jobs()
    assert len(remaining) == 1
    assert remaining[0].audience == "self"


def test_clear_history_applications_and_notifications(
    session_factory,
    applications_repository,
    notifications_repository,
):
    history = EmailHistoryRepository(session_factory)
    history.record("msg-1", "success", job_count=2)
    applications_repository.save(
        ApplicationRecord(recipient_email="hr@acme.com", job_title="Python Developer")
    )
    notifications_repository.add("Hello", "World", category="test")

    assert history.clear() == 1
    assert history.count() == 0
    assert applications_repository.clear() == 1
    assert applications_repository.count() == 0
    assert notifications_repository.clear_all() == 1
    assert notifications_repository.get_all() == []
