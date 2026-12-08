"""Tests for the approval-gated application service (Milestone 4).

These tests pin down the security contract: nothing is ever sent without an
explicit approval, a *verified* recipient, a real CV and no duplicate.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.applications import (
    ApplicantProfile,
    ApplicationError,
    ApplicationService,
    compose_fallback_draft,
)
from database.applications import ApplicationRecord
from integrations.gemini_client import ApplicationDraft, GeminiError


class _FakeGemini:
    def __init__(self, *, configured=True, draft=None, error=None):
        self.is_configured = configured
        self._draft = draft
        self._error = error

    def generate_application(self, **kwargs):
        if self._error is not None:
            raise self._error
        return self._draft or ApplicationDraft(
            subject="Generated subject",
            body="Generated body",
            cover_letter="Generated cover letter",
            engine="gemini",
        )


class _FakeGmail:
    def __init__(self, *, result=None, error=None):
        self._result = result or {"id": "msg-42", "threadId": "thr-42"}
        self._error = error
        self.sent: list[dict] = []

    def send_message(self, **kwargs):
        self.sent.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._result


def _job(**overrides) -> SimpleNamespace:
    data = {
        "id": 1,
        "job_title": "Python Developer",
        "company_name": "TechCorp",
        "job_url": "https://example.com/jobs/1",
        "application_email": "careers@techcorp.com",
        "job_description": "Build scalable services with Python.",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _applicant(tmp_path, **overrides) -> ApplicantProfile:
    cv = tmp_path / "adil_cv.txt"
    cv.write_text("Adil - Python developer with 5 years experience.", encoding="utf-8")
    data = {
        "name": "Adil",
        "email": "adil@example.com",
        "github_url": "https://github.com/adil",
        "linkedin_url": "https://www.linkedin.com/in/adil",
        "cv_path": cv,
    }
    data.update(overrides)
    return ApplicantProfile(**data)


def _service(application_repository, *, gmail=None, gemini=None, applicant=None):
    return ApplicationService(
        application_repository, gmail_client=gmail, gemini_client=gemini, applicant=applicant
    )


# --------------------------------------------------------------------------- #
# Preview
# --------------------------------------------------------------------------- #
def test_build_preview_includes_everything_the_user_reviews(application_repository, tmp_path):
    service = _service(
        application_repository,
        gemini=_FakeGemini(draft=ApplicationDraft("Subj", "Body", "Letter", engine="gemini")),
        applicant=_applicant(tmp_path),
    )

    preview = service.build_preview(_job())

    assert preview.company == "TechCorp"
    assert preview.job_title == "Python Developer"
    assert preview.recipient_email == "careers@techcorp.com"
    assert preview.recipient_valid is True
    assert preview.manual_apply_required is False
    assert preview.can_send is True
    assert preview.has_cv is True
    assert preview.cv_filename == "adil_cv.txt"
    assert preview.github_url == "https://github.com/adil"
    assert preview.linkedin_url == "https://www.linkedin.com/in/adil"
    assert preview.subject == "Subj"
    assert preview.body == "Body"


def test_build_preview_flags_manual_apply_when_no_email(application_repository, tmp_path):
    service = _service(application_repository, applicant=_applicant(tmp_path))

    preview = service.build_preview(_job(application_email=""))

    assert preview.manual_apply_required is True
    assert preview.recipient_valid is False
    assert preview.can_send is False
    assert preview.job_url == "https://example.com/jobs/1"
    assert any("apply manually" in w.lower() for w in preview.warnings)


def test_build_preview_flags_manual_apply_for_invalid_email(application_repository, tmp_path):
    service = _service(application_repository, applicant=_applicant(tmp_path))

    preview = service.build_preview(_job(application_email="not-an-email"))

    assert preview.manual_apply_required is True
    assert preview.recipient_valid is False


def test_invalid_profile_links_are_omitted_with_warning(application_repository, tmp_path):
    service = _service(
        application_repository,
        applicant=_applicant(tmp_path, github_url="not a url", linkedin_url=""),
    )

    preview = service.build_preview(_job())

    assert preview.github_url == ""
    assert preview.linkedin_url == ""
    assert any("GitHub" in w for w in preview.warnings)


def test_missing_cv_blocks_send(application_repository, tmp_path):
    service = _service(
        application_repository,
        applicant=_applicant(tmp_path, cv_path=None),
    )

    preview = service.build_preview(_job())

    assert preview.has_cv is False
    assert preview.can_send is False
    assert any("CV" in w for w in preview.warnings)


def test_fallback_template_used_when_gemini_not_configured(application_repository, tmp_path):
    service = _service(application_repository, gemini=None, applicant=_applicant(tmp_path))

    preview = service.build_preview(_job())

    assert preview.engine == "template"
    assert any("template" in w.lower() for w in preview.warnings)


def test_gemini_error_falls_back_to_template(application_repository, tmp_path):
    service = _service(
        application_repository,
        gemini=_FakeGemini(error=GeminiError("boom")),
        applicant=_applicant(tmp_path),
    )

    preview = service.build_preview(_job())

    assert preview.engine == "template"
    assert any("Gemini" in w for w in preview.warnings)


# --------------------------------------------------------------------------- #
# Sending - every safety rule
# --------------------------------------------------------------------------- #
def test_send_without_approval_raises_and_does_nothing(application_repository, tmp_path):
    gmail = _FakeGmail()
    service = _service(application_repository, gmail=gmail, applicant=_applicant(tmp_path))
    preview = service.build_preview(_job())

    with pytest.raises(ApplicationError):
        service.send(preview)  # approved defaults to False

    assert gmail.sent == []
    assert application_repository.count() == 0


def test_send_blocks_manual_apply_preview(application_repository, tmp_path):
    gmail = _FakeGmail()
    service = _service(application_repository, gmail=gmail, applicant=_applicant(tmp_path))
    preview = service.build_preview(_job(application_email=""))

    with pytest.raises(ApplicationError):
        service.send(preview, approved=True)

    assert gmail.sent == []
    assert application_repository.count() == 0


def test_send_blocks_duplicate_application(application_repository, tmp_path):
    gmail = _FakeGmail()
    service = _service(application_repository, gmail=gmail, applicant=_applicant(tmp_path))

    first = service.build_preview(_job())
    service.send(first, approved=True)

    second = service.build_preview(_job())
    assert second.already_applied is True

    with pytest.raises(ApplicationError):
        service.send(second, approved=True)

    assert len(gmail.sent) == 1


def test_send_blocks_missing_cv_file(application_repository, tmp_path):
    gmail = _FakeGmail()
    service = _service(
        application_repository,
        gmail=gmail,
        applicant=_applicant(tmp_path, cv_path=tmp_path / "does_not_exist.pdf"),
    )
    preview = service.build_preview(_job())
    assert preview.has_cv is False

    with pytest.raises(ApplicationError):
        service.send(preview, approved=True)

    assert gmail.sent == []
    assert application_repository.count() == 0


def test_send_blocks_when_gmail_unavailable(application_repository, tmp_path):
    service = _service(application_repository, gmail=None, applicant=_applicant(tmp_path))
    preview = service.build_preview(_job())

    with pytest.raises(ApplicationError):
        service.send(preview, approved=True)


def test_approved_send_persists_sent_record_with_cv_and_links(
    application_repository, tmp_path
):
    gmail = _FakeGmail()
    service = _service(
        application_repository,
        gmail=gmail,
        gemini=_FakeGemini(draft=ApplicationDraft("Subj", "Body", "Letter", engine="gemini")),
        applicant=_applicant(tmp_path),
    )
    preview = service.build_preview(_job())

    row = service.send(preview, approved=True)

    assert row.status == "sent"
    assert row.gmail_message_id == "msg-42"
    assert row.recipient_email == "careers@techcorp.com"
    assert row.cv_filename == "adil_cv.txt"
    assert row.github_url == "https://github.com/adil"
    assert row.linkedin_url == "https://www.linkedin.com/in/adil"
    assert row.application_date is not None
    assert application_repository.has_sent_for_job(1) is True

    # The real CV bytes were attached.
    attachment = gmail.sent[0]["attachments"][0]
    assert attachment.filename == "adil_cv.txt"
    assert b"Adil" in attachment.data


def test_failed_send_persists_failed_record_and_raises(application_repository, tmp_path):
    gmail = _FakeGmail(error=RuntimeError("smtp down"))
    service = _service(application_repository, gmail=gmail, applicant=_applicant(tmp_path))
    preview = service.build_preview(_job())

    with pytest.raises(ApplicationError):
        service.send(preview, approved=True)

    assert application_repository.count() == 1
    assert application_repository.status_counts() == {"failed": 1}
    assert application_repository.has_sent_for_job(1) is False


# --------------------------------------------------------------------------- #
# Deterministic fallback draft
# --------------------------------------------------------------------------- #
def test_compose_fallback_draft_uses_only_supplied_facts():
    draft = compose_fallback_draft(
        job_title="Python Developer",
        company="TechCorp",
        applicant=ApplicantProfile(name="Adil", email="adil@example.com"),
        github_url="https://github.com/adil",
        linkedin_url="https://www.linkedin.com/in/adil",
    )

    assert "Python Developer" in draft.subject
    assert "TechCorp" in draft.subject
    assert "Python Developer" in draft.body
    assert "https://github.com/adil" in draft.body
    assert "adil@example.com" in draft.body
    assert draft.engine == "template"
