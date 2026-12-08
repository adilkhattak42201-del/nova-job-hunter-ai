"""Autopilot cycle: Gmail + WhatsApp + discovery + auto-apply (v5).

One call performs a complete monitoring cycle:

1. Collect new LinkedIn / Indeed job-alert emails through Gmail.
2. Scan the WhatsApp inbox folder and any pending imported messages.
3. Search one rotating target role through the authorized discovery providers
   (Remotive, Arbeitnow, RemoteOK, RSS feeds and GitHub public hiring issues).
4. Score every new job against the CV and apply automatically when the match
   reaches the threshold; otherwise queue a Confirm / Cancel approval.

Every source is isolated: a failure in one source never stops the others.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from config.logging_config import get_logger
from config.settings import get_settings
from core.auto_apply import AutoApplyEngine
from core.whatsapp_service import WhatsAppService
from database.applications import ApplicationRepository
from database.approvals import ApprovalRepository
from database.history import EmailHistoryRepository
from database.notifications import NotificationRepository
from database.repository import JobRepository
from database.whatsapp import WhatsAppRepository


@dataclass
class AutomationSummary:
    """Aggregate result of one autopilot cycle."""

    emails_fetched: int = 0
    emails_already_processed: int = 0
    jobs_saved: int = 0
    duplicates_skipped: int = 0
    whatsapp_jobs: int = 0
    discovery_jobs: int = 0
    scored: int = 0
    auto_applied: int = 0
    pending_approvals: int = 0
    manual_required: int = 0
    discovery_role: str = ""
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "emails_fetched": self.emails_fetched,
            "emails_already_processed": self.emails_already_processed,
            "jobs_saved": self.jobs_saved,
            "duplicates_skipped": self.duplicates_skipped,
            "whatsapp_jobs": self.whatsapp_jobs,
            "discovery_jobs": self.discovery_jobs,
            "scored": self.scored,
            "auto_applied": self.auto_applied,
            "pending_approvals": self.pending_approvals,
            "manual_required": self.manual_required,
            "discovery_role": self.discovery_role,
            "errors": list(self.errors),
        }


class AutomationEngine:
    """Runs a full NOVA monitoring cycle."""

    def __init__(
        self,
        jobs_repository: JobRepository,
        history_repository: EmailHistoryRepository,
        applications_repository: ApplicationRepository,
        approvals_repository: ApprovalRepository,
        notifications_repository: NotificationRepository,
        whatsapp_repository: WhatsAppRepository,
        *,
        settings=None,
        matcher=None,
    ) -> None:
        self._jobs = jobs_repository
        self._history = history_repository
        self._applications = applications_repository
        self._approvals = approvals_repository
        self._notifications = notifications_repository
        self._whatsapp_repo = whatsapp_repository
        self._settings = settings or get_settings()
        self._logger = get_logger("nova.automation")
        self._matcher = matcher
        self._auto = AutoApplyEngine(
            jobs_repository,
            applications_repository,
            approvals_repository,
            notifications_repository,
            settings=self._settings,
            matcher=matcher,
            email_notifier=self._email_notifier,
        )
        self._whatsapp = WhatsAppService(
            jobs_repository, whatsapp_repository, matcher=matcher
        )

    @property
    def auto_apply(self) -> AutoApplyEngine:
        return self._auto

    @property
    def whatsapp(self) -> WhatsAppService:
        return self._whatsapp

    # ------------------------------------------------------------------ #
    # Cycle
    # ------------------------------------------------------------------ #
    def run(
        self,
        *,
        include_gmail: bool = True,
        include_whatsapp: bool = True,
        include_discovery: bool = True,
        discovery_limit: int = 8,
    ) -> dict:
        summary = AutomationSummary()
        saved_ids: list[int] = []

        if include_gmail:
            self._run_gmail(summary, saved_ids)

        if include_whatsapp:
            self._run_whatsapp(summary, saved_ids)

        if include_discovery:
            self._run_discovery(summary, saved_ids, limit=discovery_limit)

        # Score everything new (and anything left unscored), then apply/queue.
        try:
            summary.scored = self._auto.score_jobs(limit=100)
            auto = self._auto.process(
                saved_ids if saved_ids else None,
                audience="self",
                allow_auto=True,
            )
            summary.scored += auto.scored
            summary.auto_applied = auto.auto_applied
            summary.pending_approvals = auto.pending_approvals
            summary.manual_required = auto.manual_required
            summary.errors.extend(auto.errors)
        except Exception as exc:  # noqa: BLE001 - one bad job must not stop the cycle
            self._logger.exception("Auto-apply stage failed.")
            summary.errors.append(f"Auto-apply: {exc}")

        self._run_reply_watcher(summary)

        self._logger.info("Autopilot cycle finished: %s", summary.as_dict())
        return summary.as_dict()

    # ------------------------------------------------------------------ #
    # Sources
    # ------------------------------------------------------------------ #
    def _run_gmail(self, summary: AutomationSummary, saved_ids: list[int]) -> None:
        settings = self._settings
        # Only run Gmail when an OAuth token already exists. Requiring the token
        # (not just the client secret) prevents a background run from opening an
        # interactive consent window.
        if not settings.gmail_token_file.exists():
            summary.errors.append(
                "Gmail is not connected yet (no OAuth token found) — skipped Gmail alerts."
            )
            return
        try:
            from datetime import datetime

            from core.pipeline import JobCollectionPipeline
            from integrations.gmail_client import create_default_gmail_client

            query = settings.gmail_query
            if bool(getattr(settings, "today_only", True)):
                today = datetime.now().strftime("%Y/%m/%d")
                # Add a Gmail date guard so the automatic run focuses on today's alerts.
                if "after:" not in (query or "").lower():
                    query = f"({query}) after:{today}" if query else f"after:{today}"

            pipeline = JobCollectionPipeline(
                create_default_gmail_client(), self._jobs, self._history
            )
            result = pipeline.run(query=query)
        except Exception as exc:  # noqa: BLE001
            self._logger.warning("Gmail collection failed: %s", exc)
            summary.errors.append(f"Gmail: {exc}")
            return

        summary.emails_fetched = int(getattr(result, "emails_fetched", 0) or 0)
        summary.emails_already_processed = int(
            getattr(result, "emails_already_processed", 0) or 0
        )
        summary.jobs_saved += int(getattr(result, "jobs_saved", 0) or 0)
        summary.duplicates_skipped += int(getattr(result, "duplicates_skipped", 0) or 0)
        saved_ids.extend(getattr(result, "saved_job_ids", []) or [])

    def _run_whatsapp(self, summary: AutomationSummary, saved_ids: list[int]) -> None:
        try:
            inbox = self._whatsapp.scan_inbox()
            pending = self._whatsapp.process_pending_messages()
        except Exception as exc:  # noqa: BLE001
            self._logger.warning("WhatsApp scan failed: %s", exc)
            summary.errors.append(f"WhatsApp: {exc}")
            return

        summary.whatsapp_jobs += inbox.jobs_saved + pending.jobs_saved
        summary.duplicates_skipped += inbox.duplicates + pending.duplicates
        saved_ids.extend(inbox.saved_job_ids)
        saved_ids.extend(pending.saved_job_ids)
        summary.errors.extend(inbox.errors)
        summary.errors.extend(pending.errors)

    def _run_discovery(
        self,
        summary: AutomationSummary,
        saved_ids: list[int],
        *,
        limit: int,
    ) -> None:
        roles = [role for role in (self._settings.autopilot_roles or ()) if role.strip()]
        if not roles:
            return

        try:
            index = int(self._history.get_state("autopilot_role_index") or 0)
        except (TypeError, ValueError):
            index = 0
        role = roles[index % len(roles)]
        self._history.set_state("autopilot_role_index", str(index + 1))
        summary.discovery_role = role

        try:
            from discovery import DiscoveryQuery, create_default_discovery_service

            service = create_default_discovery_service(
                self._jobs, matcher=self._matcher
            )
            result = service.search(
                DiscoveryQuery(
                    title=role,
                    location=self._settings.discovery_location,
                    remote=False,
                    limit=limit,
                    audience="self",
                    strict_location=bool(self._settings.strict_location_filter),
                )
            )
        except Exception as exc:  # noqa: BLE001
            self._logger.warning("Discovery search failed: %s", exc)
            summary.errors.append(f"Discovery ({role}): {exc}")
            return

        summary.discovery_jobs = int(result.jobs_saved or 0)
        summary.jobs_saved += summary.discovery_jobs
        summary.duplicates_skipped += int(result.duplicates_skipped or 0)
        saved_ids.extend(result.saved_job_ids or [])
        summary.errors.extend(result.errors or [])

    def _run_reply_watcher(self, summary: AutomationSummary) -> None:
        settings = self._settings
        if not settings.gmail_token_file.exists():
            return
        try:
            from core.reply_watcher import ReplyWatcher
            from integrations.gemini_client import create_default_gemini_client
            from integrations.gmail_client import create_default_gmail_client

            watcher = ReplyWatcher(
                create_default_gmail_client(),
                self._notifications,
                self._history,
                settings=settings,
                gemini=create_default_gemini_client(),
            )
            findings = watcher.check(max_results=10)
            if findings:
                summary.errors.append(f"Reply watcher: {len(findings)} recruiter/interview reply notification(s) created.")
        except Exception as exc:  # noqa: BLE001
            self._logger.info("Reply watcher failed: %s", exc)

    # ------------------------------------------------------------------ #
    # Optional email alerts
    # ------------------------------------------------------------------ #
    def _email_notifier(self, subject: str, body: str) -> None:
        settings = self._settings
        if not settings.notify_email_enabled:
            return
        if not (settings.applicant_email or "").strip():
            return
        if not settings.gmail_token_file.exists():
            return  # never trigger an interactive OAuth flow from a background run

        from integrations.gmail_client import create_default_gmail_client

        client = create_default_gmail_client()
        client.send_message(
            to=settings.applicant_email.strip(),
            subject=subject,
            body=body,
        )
