from __future__ import annotations

from types import SimpleNamespace

from core.auto_apply import AutoApplyEngine
from core.form_auto_apply import apply_via_form
from core.models import ParsedJob
from core.reply_watcher import ReplyWatcher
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


def test_form_auto_apply_fallback_without_valid_url():
    result = apply_via_form(url="", cv_path=None, profile={"name": "Muhammad Adil"}, cover_letter="hi")
    assert result.ok is False
    assert result.status == "manual_required"
    assert "No valid job link" in result.reason


def test_70_79_job_queues_pending_and_triggers_desktop_toast(session_factory, monkeypatch):
    jobs = JobRepository(session_factory)
    apps = ApplicationRepository(session_factory)
    approvals = ApprovalRepository(session_factory)
    notifications = NotificationRepository(session_factory)
    job_id = jobs.save_job(_job(match_score=75, application_email="hr@acme.com")).job_id

    calls = []

    def fake_toast(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr("core.auto_apply.send_desktop_notification", fake_toast)
    monkeypatch.setattr("integrations.desktop_notifier.send_desktop_notification", fake_toast)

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
            notify_desktop_enabled=True,
            dashboard_url="http://localhost:8501",
            web_form_auto_apply_enabled=False,
        ),
        matcher=SimpleNamespace(cv_loaded=False),
        application_service=None,
    )
    summary = engine.process()
    assert summary.pending_approvals == 1
    pending = approvals.list_pending()
    assert len(pending) == 1
    assert pending[0].job_id == job_id

    notes = notifications.get_all(limit=10)
    assert any("Pending job for review" in n.description for n in notes)
    assert any("Pending Review" in (n.title or "") and "70" in (n.title or "") for n in notes)
    assert any("Pending Review" in (c.get("title") or "") and "70" in (c.get("title") or "") for c in calls)

