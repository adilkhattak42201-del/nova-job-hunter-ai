"""Tests for the v6 upgrades: score bands, eligibility, voice/briefing, chat."""

from __future__ import annotations

from types import SimpleNamespace

from core.agent_chat import AgentAssistant
from core.auto_apply import AutoApplyEngine
from core.eligibility import INELIGIBLE_SCORE_CAP, cap_score_for_eligibility, eligibility_blockers
from core.job_brief import build_fallback_brief, voice_alert_text
from core.matcher import JobMatcher
from core.models import ParsedJob
from core.score_bands import is_ignored_score, is_review_candidate, is_review_score, score_band
from database.applications import ApplicationRepository
from database.approvals import ApprovalRepository
from database.notifications import NotificationRepository
from database.repository import JobRepository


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


def test_score_bands():
    assert score_band(85, 80) == "auto"
    assert score_band(80, 80) == "auto"
    assert score_band(79, 80) == "review"
    assert score_band(70, 80) == "review"
    assert score_band(69, 80) == "ignore"
    assert score_band(None, 80) == "ignore"
    assert is_review_score(75, 80) is True
    assert is_ignored_score(52, 80) is True
    assert is_review_candidate(75, "low_match", 80) is True
    # 80%+ prepared items are Ready for Approval, not Pending Review (70-79).
    assert is_review_candidate(85, "auto_disabled", 80) is False
    assert is_review_candidate(85, "ready_80_email", 80) is False
    assert is_review_candidate(85, "no_email", 80) is False
    assert is_review_candidate(52, "low_match", 80) is False
    from core.score_bands import is_ready_candidate
    assert is_ready_candidate(85, "ready_80_email", 80) is True
    assert is_ready_candidate(85, "auto_disabled", 80) is True
    assert is_ready_candidate(75, "low_match", 80) is False


def test_eligibility_blocks_us_citizen_and_caps_score():
    blockers = eligibility_blockers(
        description="US citizen only. Security clearance required. Remote (US only).",
    )
    assert "US citizenship required" in blockers
    assert "Security clearance required" in blockers
    assert "Remote restricted to a foreign country" in blockers
    assert cap_score_for_eligibility(95, blockers) == INELIGIBLE_SCORE_CAP


def test_eligibility_allows_worldwide_remote():
    blockers = eligibility_blockers(
        description="Remote worldwide. Work from anywhere. No clearance needed.",
        location="Remote",
    )
    assert blockers == []


def test_matcher_caps_ineligible_job():
    class _Cv:
        text = "Python developer with Django and APIs"
        skills = ["python", "django", "api"]
        name = "Muhammad Adil"
        is_empty = False

    matcher = JobMatcher(_Cv(), gemini=None)
    result = matcher.score(
        title="Python Developer",
        description="US citizen required. Must be authorized to work in the US. Python Django APIs.",
        skills=["python", "django"],
        company="Acme",
        location="Remote (US only)",
    )
    assert result.score is not None
    assert result.score <= INELIGIBLE_SCORE_CAP
    assert "capped" in result.rationale.lower() or "blocked" in result.rationale.lower()


def test_voice_alert_text_roman_urdu():
    text = voice_alert_text(score=85, company="Odette Technologies", title="Data/ML Engineer", applied=True)
    assert "Adil bhai" in text
    assert "85%" in text
    assert "Odette Technologies" in text
    assert "Data/ML Engineer" in text
    assert "Gmail" in text


def test_fallback_brief_has_required_fields():
    job = _job(salary="", employment_type="", match_score=88, match_rationale="Strong Python match")
    brief = build_fallback_brief(job, "english")
    assert "Python Developer" in brief.role_company
    assert "Acme" in brief.role_company
    assert brief.salary == "Not mentioned"
    assert "Strong Python match" in brief.why_match


def test_mark_applied_records_manual_application(session_factory):
    jobs = JobRepository(session_factory)
    apps = ApplicationRepository(session_factory)
    approvals = ApprovalRepository(session_factory)
    notifications = NotificationRepository(session_factory)
    job_id = jobs.save_job(_job(application_email="", match_score=85)).job_id

    engine = AutoApplyEngine(
        jobs,
        apps,
        approvals,
        notifications,
        settings=SimpleNamespace(
            auto_apply_enabled=True,
            auto_apply_threshold=80.0,
            strict_location_filter=True,
            applicant_name="Muhammad Adil",
            notify_email_enabled=False,
        ),
        matcher=SimpleNamespace(cv_loaded=False),
        application_service=None,
    )
    record = engine.mark_applied(job_id)
    assert record is not None
    assert record.status == "manual"
    assert apps.has_sent_for_job(job_id) is True
    assert approvals.list_pending() == []


def test_agent_chat_answers_from_live_db_context():
    assistant = AgentAssistant(agent_name="NOVA")
    context = {
        "today_jobs": 3,
        "total_jobs": 9,
        "total_applications": 2,
        "auto_applied": 1,
        "pending_approvals": 1,
        "responses": 0,
        "threshold": 80,
        "latest_jobs": [
            {"company": "Odette Technologies", "title": "Data/ML Engineer", "match_score": 85, "status": "new", "created_at": "2026-04-20T10:00:00"},
            {"company": "Nestack", "title": "Intern", "match_score": 52, "status": "new", "created_at": "2026-04-20T09:00:00"},
        ],
        "pending_jobs": [
            {"company": "ReviewCo", "title": "Python Dev", "match_score": 75, "reason": "low_match"},
        ],
        "applications": [
            {"company": "AI Labs Inc", "title": "AI Engineer", "score": 100, "status": "auto_sent", "date": "2026-04-20T08:00:00", "recipient": "hiring@ailabs.io"},
        ],
        "manual_jobs": [],
        "email_history": [],
        "notifications": [],
    }

    reply_80 = assistant.reply("Kitni jobs 80% se upar mili?", context)
    assert "Odette Technologies" in reply_80.text
    assert "85%" in reply_80.text

    reply_pending = assistant.reply("70 wali kaun si jobs pending hain?", context)
    assert "ReviewCo" in reply_pending.text
    assert "75%" in reply_pending.text

    reply_apply = assistant.reply("Aaj kahan kahan CV upload kari?", context)
    assert "AI Labs Inc" in reply_apply.text
    assert "hiring@ailabs.io" in reply_apply.text
