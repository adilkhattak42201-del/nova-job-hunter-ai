"""Job application composition and approval-gated sending (Milestone 4).

Design goals (all enforced here, not in the UI):

* **Never send automatically** - :meth:`ApplicationService.send` refuses unless
  the caller passes ``approved=True`` for that specific application.
* **Never invent a recipient** - the address is taken *only* from the stored
  job data (or an explicit caller override); it must pass
  :func:`core.validation.is_valid_email` or the application becomes
  ``MANUAL APPLY REQUIRED``.
* **Never attach a wrong/missing CV** - the real configured CV file is read
  from disk; if it is missing, sending is blocked.
* **Credentials stay secure** - this layer never touches tokens; it only hands
  a ready-to-send message to the already-authenticated Gmail client.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from core.cv import CvError, load_cv_text
from core.validation import is_valid_email, is_valid_url
from integrations.gemini_client import ApplicationDraft, GeminiError
from integrations.gmail_client import EmailAttachment

# Sentinel used by the UI to render the "manual apply" call to action.
MANUAL_APPLY_STATUS = "manual_apply_required"


class ApplicationError(RuntimeError):
    """Raised when an application cannot be prepared or sent safely."""


@dataclass(frozen=True)
class ApplicantProfile:
    """The applicant's own details, embedded in every application."""

    name: str = ""
    email: str = ""
    github_url: str = ""
    linkedin_url: str = ""
    cv_path: Path | None = None


@dataclass
class ApplicationPreview:
    """Everything the user reviews before approving an application."""

    job_id: int | None
    company: str = ""
    job_title: str = ""
    job_url: str = ""

    recipient_email: str = ""
    recipient_valid: bool = False
    manual_apply_required: bool = False

    subject: str = ""
    body: str = ""
    cover_letter: str = ""

    cv_path: str = ""
    cv_filename: str = ""
    has_cv: bool = False

    github_url: str = ""
    linkedin_url: str = ""

    engine: str = "template"
    warnings: list[str] = field(default_factory=list)
    already_applied: bool = False

    @property
    def can_send(self) -> bool:
        """Only a validated recipient + real CV may be sent."""
        return (
            not self.manual_apply_required
            and self.recipient_valid
            and bool(self.recipient_email.strip())
            and bool(self.subject.strip())
            and bool(self.body.strip())
            and self.has_cv
        )


def _mime_for(path: Path) -> str:
    return "application/pdf" if path.suffix.lower() == ".pdf" else "application/octet-stream"


def _signature_block(applicant: ApplicantProfile, github_url: str, linkedin_url: str) -> str:
    """Build a sign-off block from whatever details the user configured."""
    lines = ["Best regards,"]
    if applicant.name.strip():
        lines.append(applicant.name.strip())
    if applicant.email.strip():
        lines.append(applicant.email.strip())
    if github_url.strip():
        lines.append(f"GitHub: {github_url.strip()}")
    if linkedin_url.strip():
        lines.append(f"LinkedIn: {linkedin_url.strip()}")
    return "\n".join(lines)


def compose_fallback_draft(
    *,
    job_title: str,
    company: str,
    applicant: ApplicantProfile,
    github_url: str = "",
    linkedin_url: str = "",
) -> ApplicationDraft:
    """Deterministic, no-network application draft used when Gemini is unavailable.

    It contains **no invented facts** about the candidate - only the role, the
    company and the links the user supplied.
    """
    role = job_title.strip() or "the advertised role"
    org = company.strip() or "your organisation"
    signature = _signature_block(applicant, github_url, linkedin_url)

    subject = f"Application for {role}" + (f" at {company.strip()}" if company.strip() else "")

    body = (
        f"Dear Hiring Team,\n\n"
        f"I am writing to apply for the {role} position at {org}. "
        f"My CV is attached for your review.\n\n"
        f"I am confident that my background and skills are well aligned with this "
        f"role, and I would welcome the opportunity to discuss how I can contribute "
        f"to your team.\n\n"
        f"{signature}\n"
    )

    cover_letter = (
        f"Dear Hiring Team,\n\n"
        f"I would like to express my interest in the {role} position at {org}. "
        f"Please find my CV attached, which details my experience and skills.\n\n"
        f"I am motivated to bring my experience to {org} and to contribute to the "
        f"success of your team in this role. I would appreciate the opportunity to "
        f"discuss my application further.\n\n"
        f"Thank you for your time and consideration.\n\n"
        f"{signature}\n"
    )

    return ApplicationDraft(subject=subject, body=body, cover_letter=cover_letter, engine="template")


class ApplicationService:
    """Prepares, previews and (only on explicit approval) sends applications."""

    def __init__(
        self,
        repository,
        *,
        gmail_client=None,
        gemini_client=None,
        applicant: ApplicantProfile | None = None,
    ) -> None:
        self._repository = repository
        self._gmail = gmail_client
        self._gemini = gemini_client
        self._applicant = applicant or ApplicantProfile()

    @property
    def applicant(self) -> ApplicantProfile:
        return self._applicant

    # ------------------------------------------------------------------ #
    # Preparation
    # ------------------------------------------------------------------ #
    def already_applied(self, job_id: int | None) -> bool:
        """Return ``True`` when a *sent* application already exists for the job."""
        return self._repository.has_sent_for_job(job_id)

    def _load_cv(self) -> tuple[str, str, bool]:
        """Return ``(cv_text, filename, has_cv)`` for the configured CV."""
        path = self._applicant.cv_path
        if path is None:
            return "", "", False
        cv_path = Path(path)
        if not cv_path.exists():
            return "", cv_path.name, False
        try:
            return load_cv_text(cv_path), cv_path.name, True
        except CvError:
            return "", cv_path.name, False

    def _resolve_links(self) -> tuple[str, str, list[str]]:
        """Return validated (github, linkedin, warnings)."""
        warnings: list[str] = []
        github = (self._applicant.github_url or "").strip()
        linkedin = (self._applicant.linkedin_url or "").strip()
        if github and not is_valid_url(github):
            warnings.append("The configured GitHub URL looks invalid and was omitted.")
            github = ""
        if linkedin and not is_valid_url(linkedin):
            warnings.append("The configured LinkedIn URL looks invalid and was omitted.")
            linkedin = ""
        if not github:
            warnings.append("No GitHub link configured - add one in Settings to include it.")
        if not linkedin:
            warnings.append("No LinkedIn link configured - add one in Settings to include it.")
        return github, linkedin, warnings

    def _generate_draft(
        self, job, cv_text: str, github: str, linkedin: str
    ) -> tuple[ApplicationDraft, list[str]]:
        """Draft the email via Gemini, falling back to the built-in template."""
        title = getattr(job, "job_title", "") or ""
        company = getattr(job, "company_name", "") or ""
        description = getattr(job, "job_description", "") or ""

        if self._gemini is not None and getattr(self._gemini, "is_configured", False):
            try:
                draft = self._gemini.generate_application(
                    cv_text=cv_text,
                    job_title=title,
                    company=company,
                    job_description=description,
                    applicant_name=self._applicant.name,
                    github_url=github,
                    linkedin_url=linkedin,
                )
                return draft, []
            except GeminiError as exc:
                draft = compose_fallback_draft(
                    job_title=title, company=company, applicant=self._applicant,
                    github_url=github, linkedin_url=linkedin,
                )
                return draft, [f"Gemini could not draft the email ({exc}); used the built-in template."]

        draft = compose_fallback_draft(
            job_title=title, company=company, applicant=self._applicant,
            github_url=github, linkedin_url=linkedin,
        )
        return draft, ["Gemini is not configured; used the built-in template."]

    def build_preview(self, job, *, recipient_email: str | None = None) -> ApplicationPreview:
        """Build a complete, reviewable application preview for ``job``.

        No email is sent here. The recipient is validated; when none exists the
        preview is flagged ``MANUAL APPLY REQUIRED`` and carries the job link.
        """
        job_id = getattr(job, "id", None)
        title = getattr(job, "job_title", "") or ""
        company = getattr(job, "company_name", "") or ""
        job_url = getattr(job, "job_url", "") or ""

        recipient = (recipient_email or getattr(job, "application_email", "") or "").strip()
        recipient_valid = is_valid_email(recipient)

        cv_text, cv_filename, has_cv = self._load_cv()
        github, linkedin, warnings = self._resolve_links()
        if not has_cv:
            if cv_filename:
                warnings.append(f"CV file '{cv_filename}' was not found - add it before sending.")
            else:
                warnings.append("No CV configured - set your CV path in Settings before sending.")

        draft, draft_warnings = self._generate_draft(job, cv_text, github, linkedin)
        warnings.extend(draft_warnings)

        already = self.already_applied(job_id)
        if already:
            warnings.append("An application has already been sent for this job.")

        manual = not recipient_valid
        if manual:
            warnings.append("No verified application email was found - apply manually using the job link.")

        return ApplicationPreview(
            job_id=job_id,
            company=company,
            job_title=title,
            job_url=job_url,
            recipient_email=recipient,
            recipient_valid=recipient_valid,
            manual_apply_required=manual,
            subject=draft.subject,
            body=draft.body,
            cover_letter=draft.cover_letter,
            cv_path=str(self._applicant.cv_path or ""),
            cv_filename=cv_filename,
            has_cv=has_cv,
            github_url=github,
            linkedin_url=linkedin,
            engine=draft.engine,
            warnings=warnings,
            already_applied=already,
        )

    # ------------------------------------------------------------------ #
    # Sending (explicit approval required)
    # ------------------------------------------------------------------ #
    def send(
        self,
        preview: ApplicationPreview,
        *,
        approved: bool = False,
        auto: bool = False,
    ):
        """Send an approved application and persist the outcome.

        ``auto=True`` is used by the auto-apply engine once the CV match has
        reached the configured threshold (80% by default). It still passes the
        same recipient / CV / duplicate safety checks.

        Raises :class:`ApplicationError` for every safety violation (no
        approval, unverified recipient, duplicate, missing CV, Gmail failure).
        """
        if not approved:
            raise ApplicationError("Sending requires explicit approval for this application.")

        recipient = (preview.recipient_email or "").strip()
        if preview.manual_apply_required or not preview.recipient_valid or not is_valid_email(recipient):
            raise ApplicationError("No verified recipient email address - apply manually instead.")

        if preview.already_applied or self.already_applied(preview.job_id):
            raise ApplicationError("An application has already been sent for this job.")

        if self._gmail is None:
            raise ApplicationError("The Gmail client is not available - cannot send.")

        cv_path = self._applicant.cv_path
        if cv_path is None:
            raise ApplicationError("No CV is configured - set NOVA_CV_PATH before sending.")
        cv_file = Path(cv_path)
        if not cv_file.exists():
            raise ApplicationError(f"CV file not found at '{cv_file}' - add your CV before sending.")

        attachments = [EmailAttachment(cv_file.name, cv_file.read_bytes(), _mime_for(cv_file))]

        base = dict(
            job_id=preview.job_id,
            job_title=preview.job_title,
            company_name=preview.company,
            job_url=preview.job_url,
            recipient_email=recipient,
            subject=preview.subject,
            body=preview.body,
            cover_letter=preview.cover_letter,
            cv_filename=cv_file.name,
            github_url=preview.github_url,
            linkedin_url=preview.linkedin_url,
            engine=preview.engine,
        )

        try:
            result = self._gmail.send_message(
                to=recipient,
                subject=preview.subject,
                body=preview.body,
                attachments=attachments,
            )
        except Exception as exc:  # noqa: BLE001 - record any send failure
            self._repository.save(
                _record(status="failed", error=str(exc), gmail_message_id="", **base)
            )
            raise ApplicationError(f"Gmail could not send the application: {exc}") from exc

        from core.status import ApplicationStatus

        return self._repository.save(
            _record(
                status=ApplicationStatus.AUTO_SENT if auto else ApplicationStatus.SENT,
                error=None,
                gmail_message_id=result.get("id", ""),
                gmail_thread_id=result.get("threadId", ""),
                **base,
            )
        )

    # ------------------------------------------------------------------ #
    # Response tracking (v5)
    # ------------------------------------------------------------------ #
    def check_responses(self, *, notifier=None) -> int:
        """Check Gmail threads for replies to sent applications.

        Returns the number of applications newly marked as replied. Failures
        for individual threads are ignored so one bad thread cannot stop the
        scan.
        """
        if self._gmail is None:
            return 0

        updated = 0
        for application in self._repository.sent_with_threads():
            if (application.response_status or "none") == "replied":
                continue
            try:
                reply = self._gmail.thread_reply_snippet(application.gmail_thread_id)
            except Exception:  # noqa: BLE001 - one bad thread must not stop the scan
                continue
            if not reply:
                continue
            self._repository.update_response(
                application.id, status="replied", snippet=reply
            )
            updated += 1
            if notifier is not None:
                try:
                    notifier(application, reply)
                except Exception:  # noqa: BLE001 - notification must not break the scan
                    pass
        return updated


def _record(*, status: str, error, gmail_message_id: str, gmail_thread_id: str = "", **fields):
    """Build an :class:`ApplicationRecord` from the preview fields."""
    from database.applications import ApplicationRecord

    return ApplicationRecord(
        status=status,
        error=error,
        gmail_message_id=gmail_message_id,
        gmail_thread_id=gmail_thread_id,
        **fields,
    )


def create_default_application_service(repository) -> ApplicationService:
    """Build an :class:`ApplicationService` from environment-driven settings."""
    from config.settings import get_settings
    from core.cv import resolve_active_cv_path
    from integrations.gemini_client import create_default_gemini_client
    from integrations.gmail_client import create_default_gmail_client

    settings = get_settings()
    applicant = ApplicantProfile(
        name=settings.applicant_name,
        email=settings.applicant_email,
        github_url=settings.applicant_github,
        linkedin_url=settings.applicant_linkedin,
        cv_path=resolve_active_cv_path(settings.cv_path),
    )
    return ApplicationService(
        repository,
        gmail_client=create_default_gmail_client(),
        gemini_client=create_default_gemini_client(),
        applicant=applicant,
    )
