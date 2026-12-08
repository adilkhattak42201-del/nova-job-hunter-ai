"""CV match -> automatic / review-gated job applications (v5).

Rules implemented here (and nowhere else):

* A job scoring **80 % or more** (configurable) against the CV is applied to
  automatically through Gmail with the real CV attached.
* A job scoring **70 - 79 %** becomes a *review request*: the user reads a
  multilingual briefing and chooses **Confirm & Apply** or **Cancel**.
* A job scoring **below 70 %** is ignored completely - it is never auto-applied
  and never appears in the pending-approval inbox.
* Jobs that demand US citizenship, a security clearance, US/EU/UK work
  authorisation or a foreign-only remote location are capped at 20 % and
  skipped by the eligibility rule in :mod:`core.eligibility`.
* A high-scoring job with **no application email** cannot be emailed; it is
  flagged as *manual apply required* and the job link is shown instead. The UI
  lets the user press **Mark as Applied** once they have applied manually.
* Jobs found for **someone else** (``audience="other"``) are never auto-applied.
* Foreign on-site jobs are never auto-applied while the strict Karachi /
  Pakistan + Remote filter is on.

The engine never invents a recipient, never sends without a real CV file and
never sends a duplicate application for the same job.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from config.logging_config import get_logger
from config.settings import get_settings
from core.applications import (
    ApplicationError,
    ApplicationService,
    create_default_application_service,
)
from core.categories import is_allowed_location
from core.eligibility import (
    INELIGIBLE_SCORE_CAP,
    eligibility_blockers,
    eligibility_note,
)
from core.job_brief import voice_alert_text
from core.matcher import JobMatcher
from core.score_bands import (
    BAND_AUTO,
    BAND_IGNORE,
    BAND_REVIEW,
    REVIEW_MIN_SCORE,
    score_band,
)
from core.validation import is_valid_email
from database.applications import ApplicationRecord, ApplicationRepository
from database.approvals import ApprovalRepository
from database.notifications import NotificationRepository
from database.repository import JobRepository
from integrations.desktop_notifier import send_desktop_notification


@dataclass
class AutoApplySummary:
    """Outcome of one auto-apply pass."""

    scored: int = 0
    auto_applied: int = 0
    pending_approvals: int = 0
    manual_required: int = 0
    skipped: int = 0
    ignored: int = 0
    ineligible: int = 0
    errors: list[str] = field(default_factory=list)
    applied_job_ids: list[int] = field(default_factory=list)
    pending_job_ids: list[int] = field(default_factory=list)
    manual_job_ids: list[int] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "scored": self.scored,
            "auto_applied": self.auto_applied,
            "pending_approvals": self.pending_approvals,
            "manual_required": self.manual_required,
            "skipped": self.skipped,
            "ignored": self.ignored,
            "ineligible": self.ineligible,
            "errors": list(self.errors),
            "applied_job_ids": list(self.applied_job_ids),
            "pending_job_ids": list(self.pending_job_ids),
            "manual_job_ids": list(self.manual_job_ids),
        }


class AutoApplyEngine:
    """Scores jobs and applies automatically / queues review requests."""

    def __init__(
        self,
        jobs_repository: JobRepository,
        applications_repository: ApplicationRepository,
        approvals_repository: ApprovalRepository,
        notifications_repository: NotificationRepository,
        *,
        settings=None,
        matcher: JobMatcher | None = None,
        application_service: ApplicationService | None = None,
        email_notifier=None,
    ) -> None:
        self._jobs = jobs_repository
        self._applications = applications_repository
        self._approvals = approvals_repository
        self._notifications = notifications_repository
        self._settings = settings or get_settings()
        self._matcher = matcher
        self._service = application_service
        self._email_notifier = email_notifier
        self._logger = get_logger("nova.auto_apply")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    @property
    def threshold(self) -> float:
        return float(self._settings.auto_apply_threshold or 80.0)

    @property
    def auto_apply_enabled(self) -> bool:
        return bool(self._settings.auto_apply_enabled)

    @property
    def review_min_score(self) -> float:
        return REVIEW_MIN_SCORE

    def score_jobs(self, job_ids: list[int] | None = None, *, limit: int = 100) -> int:
        """Score jobs that do not have a match score yet. Returns scored count."""
        matcher = self._get_matcher()
        if matcher is None or not matcher.cv_loaded:
            return 0

        jobs = (
            self._jobs.jobs_by_ids(job_ids)
            if job_ids
            else self._jobs.unscored_jobs(limit=limit)
        )
        scored = 0
        for job in jobs:
            if job.match_score is not None:
                continue
            result = matcher.score(
                title=job.job_title or "",
                description=job.job_description or "",
                skills=job.skills_list,
                company=job.company_name or "",
                location=job.location or "",
            )
            if result.score is None:
                continue
            self._jobs.update_match_score(job.id, result.score, result.rationale)
            job.match_score = result.score
            job.match_rationale = result.rationale
            scored += 1
        return scored

    def process(
        self,
        job_ids: list[int] | None = None,
        *,
        audience: str = "self",
        allow_auto: bool = True,
        limit: int = 200,
    ) -> AutoApplySummary:
        """Score, auto-apply and queue review requests for the given / newest jobs."""
        summary = AutoApplySummary()
        summary.scored = self.score_jobs(job_ids)
        # Drop stale approvals left over from the old "< 80 %" rule.
        self.cleanup_pending()

        jobs = (
            self._jobs.jobs_by_ids(job_ids)
            if job_ids
            else self._jobs.all_jobs(limit=limit)
        )
        for job in jobs:
            self._process_one(job, summary, audience=audience, allow_auto=allow_auto)
        return summary

    def approve(self, job_id: int):
        """Apply to a review job after the user pressed **Confirm & Apply**."""
        job = self._jobs.get_job(job_id)
        if job is None:
            raise ApplicationError("That job no longer exists.")
        if self._applications.has_sent_for_job(job_id):
            self._approvals.decide_for_job(job_id, "approved")
            return None

        if not is_valid_email(job.application_email or ""):
            raise ApplicationError(
                "No verified application email was found. Open the job link and use "
                "Mark as Applied once you have applied manually."
            )

        service = self._get_service()
        preview = service.build_preview(job)
        if preview.manual_apply_required:
            raise ApplicationError(
                "No verified application email was found. Use the job link to apply manually."
            )

        record = service.send(preview, approved=True)
        self._approvals.decide_for_job(job_id, "approved")
        self._notify_applied(job, record, channel="Gmail")
        return record

    def mark_applied(self, job_id: int, *, note: str = ""):
        """Record a *manual* application (no email is sent)."""
        job = self._jobs.get_job(job_id)
        if job is None:
            raise ApplicationError("That job no longer exists.")
        if self._applications.has_sent_for_job(job_id):
            self._approvals.decide_for_job(job_id, "approved")
            return None

        from core.status import ApplicationStatus

        record = self._applications.save(
            ApplicationRecord(
                recipient_email=(job.application_email or "").strip(),
                job_id=job_id,
                job_title=job.job_title or "",
                company_name=job.company_name or "",
                job_url=job.job_url or "",
                subject="Manual application",
                body=(note or "Marked as applied manually by the user.").strip(),
                status=ApplicationStatus.MANUAL,
                engine="manual",
            )
        )
        self._approvals.decide_for_job(job_id, "approved", decided_by="user")
        self._notify(
            title=f"Marked as applied — {job.job_title or 'Job'}",
            description=(
                f"{job.job_title or 'This role'} at {job.company_name or 'the company'} "
                "was marked as applied manually. No email was sent by NOVA."
            ),
            category="application",
            related_item_id=job_id,
        )
        return record

    def reject(self, job_id: int, *, reason: str = "Cancelled by user") -> None:
        """Reject a pending review request (no email is sent)."""
        self._approvals.decide_for_job(job_id, "rejected", decided_by="user")
        job = self._jobs.get_job(job_id)
        title = getattr(job, "job_title", "") or f"Job #{job_id}"
        self._notify(
            title=f"Application cancelled — {title}",
            description=f"{reason}. No email was sent.",
            category="approval",
            related_item_id=job_id,
        )

    def _is_non_core_job(self, job) -> bool:
        """True for Office Boy/Driver/Rider/Helper/Peon/other non-core roles."""
        title = (getattr(job, "job_title", "") or "").lower()
        desc = (getattr(job, "job_description", "") or "").lower()
        category = (getattr(job, "job_category", "") or "").lower()
        audience = (getattr(job, "audience", "") or "self").lower()
        hay = f"{title} {category} {desc[:1200]}"
        non_core_keywords = [
            "office boy", "office assistant boy", "peon", "driver", "rider", "delivery rider",
            "dispatch rider", "helper", "packing helper", "cleaner", "sweeper", "guard", "security guard",
            "cook", "waiter", "maid", "housekeeping", "loader", "tea boy", "naib qasid",
            "graphic designer", "graphics designer", "graphics designing", "graphic designing",
        ]
        if audience == "other":
            return True
        if any(k in title for k in non_core_keywords):
            return True
        core_keywords = [
            "python", "ai ", " ai", "artificial intelligence", "machine learning", " ml ", "data science",
            "data scientist", "data analyst", "automation", "n8n", "software", "developer",
            "engineer", "backend", "frontend", "full stack", "django", "flask", "fastapi",
            "llm", "nlp", "computer vision", "agent", "chatbot",
        ]
        has_core = any(k in f" {hay} " for k in core_keywords)
        if not has_core and any(k in hay for k in non_core_keywords):
            return True
        return False

    def cleanup_pending(self) -> int:
        """Reject stale approvals that no longer belong in the review inbox.

        This removes rows created by the old "everything below 80 %" rule:
        jobs below 70 %, and 80 %+ jobs with no email (which are now surfaced
        as *manual apply required* instead).
        """
        rejected = 0
        for request in self._approvals.list_pending(limit=2000):
            job = self._jobs.get_job(request.job_id) if request.job_id else None
            score = request.match_score
            if score is None and job is not None:
                score = job.match_score
            if self._is_review_candidate(score, request.reason, job):
                continue
            self._approvals.decide_for_job(request.job_id, "rejected", decided_by="system")
            rejected += 1
        return rejected

    # ------------------------------------------------------------------ #
    # Per-job logic
    # ------------------------------------------------------------------ #
    def _process_one(
        self,
        job,
        summary: AutoApplySummary,
        *,
        audience: str,
        allow_auto: bool,
    ) -> None:
        job_id = int(job.id)
        if self._applications.has_sent_for_job(job_id):
            summary.skipped += 1
            return

        score = job.match_score
        if score is None:
            summary.skipped += 1
            return

        # Non-core/other jobs (Office Boy, Driver, Graphic Designer, Packing Helper etc.)
        # Route to Jobs for Others tab only. No auto-apply, no 70-79 popup/notification.
        if self._is_non_core_job(job):
            summary.skipped += 1
            self._approvals.decide_for_job(job_id, "rejected", decided_by="system")
            try:
                # Keep visible in Jobs for Others tab.
                if (getattr(job, "audience", "") or "self") != "other":
                    with self._jobs._session_factory() as session:  # noqa: SLF001
                        from database.models import Job
                        row = session.get(Job, job_id)
                        if row is not None:
                            row.audience = "other"
                            session.commit()
            except Exception:
                pass
            return

        # --- Strict eligibility rule (v5) ------------------------------ #
        blockers = eligibility_blockers(
            title=job.job_title or "",
            description=job.job_description or "",
            skills=job.skills_list,
            location=job.location or "",
            company=job.company_name or "",
        )
        if blockers:
            capped = min(float(score), INELIGIBLE_SCORE_CAP)
            if capped != float(score):
                self._jobs.update_match_score(
                    job_id, capped, eligibility_note(blockers)
                )
                job.match_score = capped
            summary.ineligible += 1
            summary.skipped += 1
            self._approvals.decide_for_job(job_id, "rejected", decided_by="system")
            return

        if not is_allowed_location(
            job.location or "",
            is_remote=bool(job.is_remote),
            description=job.job_description or "",
            title=job.job_title or "",
            strict=bool(self._settings.strict_location_filter),
        ):
            summary.skipped += 1
            self._approvals.decide_for_job(job_id, "rejected", decided_by="system")
            return

        band = score_band(score, self.threshold)
        has_email = is_valid_email(job.application_email or "")

        # Freshness guard: when today-only is on, require verified publication date = today (PK).
        if bool(getattr(self._settings, "today_only", False)):
            from core.time_utils import today_pk, to_pk_date

            pub = getattr(job, "published_at", None) or getattr(job, "email_date", None)
            pub_date = to_pk_date(pub)
            if pub_date != today_pk():
                summary.skipped += 1
                return

        # --- Below 70 %: ignore completely (NO pending, NO popup/voice) ---- #
        if band == BAND_IGNORE:
            summary.ignored += 1
            summary.skipped += 1
            self._approvals.decide_for_job(job_id, "rejected", decided_by="system")
            return

        # --- No email: 80%+ becomes Ready for Approval (manual/form), 70-79% review ---- #
        if not has_email:
            if band == BAND_AUTO:
                summary.manual_required += 1
                summary.manual_job_ids.append(job_id)
                self._queue_approval(
                    job,
                    reason="ready_80_manual",
                    note=(
                        "80%+ match. No verified application email found. "
                        "Prepared for manual/form apply: open the direct job link, review details, "
                        "then submit manually and press Mark as Applied. "
                        "If a supported form is detected, you can approve form auto-fill/submit."
                    ),
                    summary=summary,
                )
                return
            summary.manual_required += 1
            summary.manual_job_ids.append(job_id)
            self._queue_approval(
                job,
                reason="no_email",
                note=(
                    "No application email was found. Open the job link, apply "
                    "manually, then press Mark as Applied."
                ),
                summary=summary,
            )
            return

        # --- 80%+ core job with valid email: auto-apply as normal ---- #
        if band == BAND_AUTO:
            if self.auto_apply_enabled and allow_auto:
                self._auto_apply(job, summary)
                return
            self._queue_approval(
                job,
                reason="auto_disabled",
                note="Auto-apply is OFF. Review and explicitly approve before sending.",
                summary=summary,
            )
            return

        # --- 70-79 % review band --------------------------------------- #
        self._queue_approval(
            job,
            reason="low_match",
            note=(
                f"Match {float(score):.0f}% is in the 70-79% review band. "
                "Read the briefing, then Confirm & Apply or Cancel."
            ),
            summary=summary,
        )

    def _auto_apply(self, job, summary: AutoApplySummary) -> None:
        service = self._get_service()
        try:
            preview = service.build_preview(job)
            if preview.manual_apply_required:
                summary.manual_required += 1
                summary.manual_job_ids.append(int(job.id))
                self._notify_manual(job)
                return
            record = service.send(preview, approved=True, auto=True)
        except Exception as exc:  # noqa: BLE001 - record and queue for review
            self._logger.warning("Auto-apply failed for job %s: %s", job.id, exc)
            summary.errors.append(f"Job #{job.id}: {exc}")
            self._queue_approval(
                job,
                reason="send_failed",
                note=f"Automatic send failed: {exc}",
                summary=summary,
            )
            return

        summary.auto_applied += 1
        summary.applied_job_ids.append(int(job.id))
        self._approvals.decide_for_job(int(job.id), "approved", decided_by="auto")
        self._notify_applied(job, record, channel="Gmail")

    def _queue_approval(
        self,
        job,
        *,
        reason: str,
        note: str,
        summary: AutoApplySummary,
    ) -> None:
        existing = self._approvals.get_pending_for_job(int(job.id))
        request = self._approvals.get_or_create_pending(
            int(job.id),
            match_score=job.match_score,
            reason=reason,
            note=note,
        )
        summary.pending_approvals += 1
        summary.pending_job_ids.append(int(job.id))

        if existing is not None:
            return  # already in the review inbox; do not notify twice

        title = job.job_title or f"Job #{job.id}"
        company = job.company_name or "Unknown company"
        score = job.match_score or 0
        score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "N/A"
        if reason in {"ready_80_email", "ready_80_manual"}:
            description = (
                f"Ready for approval: {title} at {company} ({score_text}). "
                "Tailored application prepared. Review and explicitly approve before sending/submitting."
            )
            self._notify(
                title="NOVA Job Hunter — Ready for Approval (80-100%)",
                description=description,
                category="approval",
                related_item_id=job.id,
            )
            return
        if reason == "other_non_core":
            description = (
                f"Pending (Other/Non-core): {title} at {company} ({score_text}). "
                "Not auto-applied. Review the job link and decide manually."
            )
            self._notify(
                title="NOVA Job Hunter — Pending (Other/Non-core Job)",
                description=description,
                category="approval",
                related_item_id=job.id,
            )
            self._desktop_notify(title=title, company=company, score=score, applied=False, job_url=(getattr(job,'job_url','') or ''))
            return
        if reason == "no_email":
            description = (
                f"Pending job for review: {title} at {company} ({score_text}) — "
                "No email found. Open job link, then Mark as Applied ya Cancel karein."
            )
        elif reason == "send_failed":
            description = (
                f"Ready for approval: {title} at {company} ({score_text}) — "
                "Previous auto-send failed. Review and explicitly approve before sending."
            )
            self._notify(
                title="NOVA Job Hunter — Ready for Approval (80-100%)",
                description=description,
                category="approval",
                related_item_id=job.id,
            )
            return
        elif reason == "auto_disabled":
            description = (
                f"Ready for approval: {title} at {company} ({score_text}) — "
                "Prepared. Review and explicitly approve before sending."
            )
            self._notify(
                title="NOVA Job Hunter — Ready for Approval (80-100%)",
                description=description,
                category="approval",
                related_item_id=job.id,
            )
            return
        else:
            description = (
                f"Pending job for review: {title} at {company} ({score_text}) — "
                "Dashboard mein Confirm ya Cancel karein."
            )

        self._notify(
            title="NOVA Job Hunter — Pending Review (70-79%)",
            description=description,
            category="approval",
            related_item_id=job.id,
        )
        self._desktop_notify(title=title, company=company, score=score, applied=False, job_url=(getattr(job,'job_url','') or ''))

    def _is_review_candidate(self, score, reason: str | None, job) -> bool:
        """Whether an existing approval row belongs in review/ready inbox."""
        from core.score_bands import is_review_candidate, is_ready_candidate

        if (reason or "") == "other_non_core":
            return False
        if is_ready_candidate(score, reason, self.threshold):
            # 80%+ ready rows stay.
            return True
        if not is_review_candidate(score, reason, self.threshold):
            return False
        # A 70-79 % no-email job is a valid review row; an 80%+ no-email job is
        # surfaced as ready/manual instead, so it is never a review row.
        if (reason or "") == "no_email" and score_band(score, self.threshold) == BAND_AUTO:
            return False
        return True

    def _try_web_form_apply(self, job) -> bool:
        """Best-effort Playwright web-form apply for 80%+ jobs with a valid URL."""
        settings = self._settings
        if not bool(getattr(settings, "web_form_auto_apply_enabled", True)):
            return False
        url = (getattr(job, "job_url", "") or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return False
        try:
            from core.form_auto_apply import apply_via_form
            from core.cv import resolve_active_cv_path

            cv_path = resolve_active_cv_path(getattr(settings, "cv_path", None))
            profile = {
                "name": getattr(settings, "applicant_name", "") or "Muhammad Adil",
                "email": getattr(settings, "applicant_email", "") or "",
                "phone": getattr(settings, "applicant_phone", "") or "",
                "city": "Karachi, Pakistan",
                "location": "Karachi, Pakistan",
                "linkedin": getattr(settings, "applicant_linkedin", "") or "",
                "github": getattr(settings, "applicant_github", "") or "",
            }
            cover_letter = ""
            try:
                service = self._get_service()
                preview = service.build_preview(job)
                cover_letter = preview.cover_letter or preview.body or ""
            except Exception:
                cover_letter = ""
            result = apply_via_form(
                url=url,
                cv_path=cv_path,
                profile=profile,
                cover_letter=cover_letter,
                headless=bool(getattr(settings, "web_form_headless", True)),
            )
            if not result.ok:
                self._logger.info("Web form apply not completed for job %s: %s", getattr(job, "id", None), result.reason)
                return False

            # Record in Application History
            from core.status import ApplicationStatus
            record = self._applications.save(
                ApplicationRecord(
                    recipient_email=(getattr(job, "application_email", "") or "").strip(),
                    job_id=getattr(job, "id", None),
                    job_title=getattr(job, "job_title", "") or "",
                    company_name=getattr(job, "company_name", "") or "",
                    job_url=url,
                    subject=f"Web form application: {getattr(job, 'job_title', '') or 'Role'}",
                    body=(cover_letter or "")[:20000],
                    status=ApplicationStatus.AUTO_SENT,
                    engine="web_form",
                )
            )
            self._notify_applied(job, record, channel="Web Form")
            return True
        except Exception as exc:  # noqa: BLE001
            self._logger.warning("Web form auto-apply failed: %s", exc)
            return False

    # ------------------------------------------------------------------ #
    # Notifications
    # ------------------------------------------------------------------ #
    def _notify_applied(self, job, record, *, channel: str = "Gmail") -> None:
        from datetime import datetime

        title = job.job_title or "the role"
        company = job.company_name or "the company"
        score = job.match_score
        score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "N/A"
        when = datetime.now().strftime("%I:%M %p").lstrip("0")
        message = (
            f"Applied for this job: {title} at {company} ({score_text}) via {channel} at {when}."
        )
        self._notify(
            title="NOVA Job Hunter — Applied for this job!",
            description=message,
            category="application",
            related_item_id=job.id,
        )
        self._desktop_notify_applied(title=title, company=company, score=score, channel=channel, when=when, job_url=(getattr(job,'job_url','') or ''))
        self._send_email_alert(
            subject=f"NOVA applied: {title} at {company}",
            body=(
                f"{message}\n\nRecipient: {getattr(record, 'recipient_email', '')}\n"
                f"Gmail message id: {getattr(record, 'gmail_message_id', '')}\n"
                f"Match score: {score if score is not None else '—'}\n"
                f"Job link: {job.job_url or '—'}"
            ),
        )

    def _notify_manual(self, job) -> None:
        title = job.job_title or "the role"
        company = job.company_name or "the company"
        score = job.match_score
        score_text = f"{float(score):.0f}%" if score is not None else "high"
        link = job.job_url or ""
        self._notify(
            title=f"Manual apply required — {title}",
            description=(
                f"Adil bhai, {title} at {company} matches {score_text}, but no "
                "application email was found. Open the job link and apply manually, "
                "then press Mark as Applied."
                + (f" Link: {link}" if link else "")
            ),
            category="manual_apply",
            related_item_id=job.id,
        )
        self._desktop_notify(title=title, company=company, score=score, applied=False, job_url=(getattr(job,'job_url','') or ''))

    def _notify(self, *, title: str, description: str, category: str, related_item_id=None) -> None:
        try:
            self._notifications.add(
                title=title,
                description=description,
                category=category,
                related_item_id=related_item_id,
            )
        except Exception:  # noqa: BLE001 - notifications must never break automation
            self._logger.exception("Could not store notification: %s", title)

    def _desktop_notify(self, *, title: str, company: str, score, applied: bool, job_url: str = "") -> None:
        """Send a Windows desktop toast (best-effort, never raises)."""
        try:
            if not bool(getattr(self._settings, "notify_desktop_enabled", True)):
                return
            score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "N/A"
            if applied:
                toast_title = "NOVA Job Hunter — Applied for this job!"
                message = f"Applied for this job: {title} at {company} ({score_text}) via Gmail."
            else:
                toast_title = "NOVA Job Hunter — Pending Review (70–79%)"
                message = (
                    f"Pending job for review: {title} at {company} ({score_text}) — "
                    "Dashboard mein Confirm ya Cancel karein."
                )
            send_desktop_notification(
                title=toast_title,
                message=message,
                url=(job_url or "").strip() or getattr(self._settings, "dashboard_url", "http://localhost:8501"),
                enabled=True,
            )
        except Exception as exc:  # noqa: BLE001
            self._logger.info("Desktop toast skipped: %s", exc)

    def _desktop_notify_applied(self, *, title: str, company: str, score, channel: str, when: str, job_url: str = "") -> None:
        """Toast for actual applications (Gmail/Web Form)."""
        try:
            if not bool(getattr(self._settings, "notify_desktop_enabled", True)):
                return
            score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "N/A"
            message = f"Applied for this job: {title} at {company} ({score_text}) via {channel} at {when}."
            send_desktop_notification(
                title="NOVA Job Hunter — Applied for this job!",
                message=message,
                url=getattr(self._settings, "dashboard_url", "http://localhost:8501"),
                enabled=True,
            )
        except Exception as exc:  # noqa: BLE001
            self._logger.info("Desktop toast skipped: %s", exc)

    def _send_email_alert(self, *, subject: str, body: str) -> None:
        if not self._settings.notify_email_enabled or self._email_notifier is None:
            return
        try:
            self._email_notifier(subject, body)
        except Exception as exc:  # noqa: BLE001 - alert failures are non-fatal
            self._logger.warning("Email alert failed: %s", exc)

    # ------------------------------------------------------------------ #
    # Lazily-built collaborators
    # ------------------------------------------------------------------ #
    def _get_matcher(self) -> JobMatcher | None:
        if self._matcher is None:
            try:
                from core.matcher import create_default_matcher

                self._matcher = create_default_matcher()
            except Exception:  # noqa: BLE001 - missing CV must not crash automation
                self._matcher = None
        return self._matcher

    def _get_service(self) -> ApplicationService:
        if self._service is None:
            self._service = create_default_application_service(self._applications)
        return self._service
