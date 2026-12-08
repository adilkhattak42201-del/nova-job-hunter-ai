"""WhatsApp group job ingestion (v5).

The service connects the WhatsApp parser, the job repository and the optional
CV matcher. It supports three input paths:

1. **Paste / upload** - the user pastes chat text or uploads a ``.txt`` export.
2. **Inbox folder** - files dropped into ``data/whatsapp_inbox`` are scanned.
3. **Pending messages** - messages already stored in the DB but not parsed yet.

Nothing is read from WhatsApp directly; no account data leaves the machine.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from config.logging_config import get_logger
from config.settings import get_settings
from core.matcher import JobMatcher
from core.whatsapp_parser import WhatsAppParser
from database.repository import JobRepository
from database.whatsapp import WhatsAppRepository


@dataclass
class WhatsAppImportResult:
    """Outcome of importing one chat text / inbox file."""

    messages: int = 0
    jobs_found: int = 0
    jobs_saved: int = 0
    duplicates: int = 0
    saved_job_ids: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "messages": self.messages,
            "jobs_found": self.jobs_found,
            "jobs_saved": self.jobs_saved,
            "duplicates": self.duplicates,
            "saved_job_ids": list(self.saved_job_ids),
            "errors": list(self.errors),
        }


class WhatsAppService:
    """Imports WhatsApp job posts into the shared jobs database."""

    def __init__(
        self,
        jobs_repository: JobRepository,
        whatsapp_repository: WhatsAppRepository,
        *,
        matcher: JobMatcher | None = None,
        parser: WhatsAppParser | None = None,
    ) -> None:
        self._jobs = jobs_repository
        self._whatsapp = whatsapp_repository
        self._matcher = matcher
        self._parser = parser or WhatsAppParser()
        self._logger = get_logger("nova.whatsapp")

    # ------------------------------------------------------------------ #
    # Import
    # ------------------------------------------------------------------ #
    def import_text(
        self,
        text: str,
        *,
        group_id: int | None = None,
        sender: str = "",
        received_at: datetime | None = None,
        audience: str = "self",
    ) -> WhatsAppImportResult:
        result = WhatsAppImportResult(messages=1)
        group = self._whatsapp.get_group(group_id) if group_id else None
        source_name = f"WhatsApp: {group.name}" if group else "WhatsApp"

        jobs = self._parser.parse_text(text, source_name=source_name, audience=audience)
        result.jobs_found = len(jobs)
        if jobs:
            batch = self._jobs.save_many(jobs)
            result.jobs_saved = batch.created
            result.duplicates = batch.duplicates
            result.saved_job_ids = list(batch.saved_job_ids)
            self._score(result.saved_job_ids)

        self._whatsapp.add_message(
            group_id=group_id,
            message_text=text,
            sender=sender,
            received_at=received_at,
            processed=True,
            jobs_found=result.jobs_found,
        )
        if group_id:
            self._whatsapp.touch_scan(
                group_id, messages=1, jobs=result.jobs_found
            )
        self._logger.info(
            "WhatsApp import: group=%s found=%d saved=%d duplicates=%d",
            group_id,
            result.jobs_found,
            result.jobs_saved,
            result.duplicates,
        )
        return result

    def import_file(
        self,
        path: str | Path,
        *,
        group_id: int | None = None,
        audience: str = "self",
        move_to_processed: bool = False,
    ) -> WhatsAppImportResult:
        file_path = Path(path)
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            result = WhatsAppImportResult()
            result.errors.append(f"{file_path.name}: {exc}")
            return result

        result = self.import_text(text, group_id=group_id, audience=audience)
        if move_to_processed:
            processed = file_path.parent / "processed"
            processed.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(file_path), str(processed / file_path.name))
            except OSError:
                pass
        return result

    def scan_inbox(self, *, audience: str = "self") -> WhatsAppImportResult:
        """Scan ``data/whatsapp_inbox/*.txt`` and import every file."""
        settings = get_settings()
        inbox = Path(settings.whatsapp_inbox_dir)
        inbox.mkdir(parents=True, exist_ok=True)

        groups = self._whatsapp.list_groups(only_enabled=True)
        default_group = groups[0].id if groups else None

        total = WhatsAppImportResult()
        for file_path in sorted(inbox.glob("*.txt")):
            # If the filename contains a group name, use that group.
            group_id = default_group
            for group in groups:
                safe_name = "".join(
                    ch for ch in group.name.lower() if ch.isalnum() or ch in " -_"
                ).strip()
                if safe_name and safe_name in file_path.stem.lower():
                    group_id = group.id
                    break

            result = self.import_file(
                file_path,
                group_id=group_id,
                audience=audience,
                move_to_processed=True,
            )
            total.messages += result.messages
            total.jobs_found += result.jobs_found
            total.jobs_saved += result.jobs_saved
            total.duplicates += result.duplicates
            total.saved_job_ids.extend(result.saved_job_ids)
            total.errors.extend(result.errors)
        return total

    def process_pending_messages(self, *, audience: str = "self") -> WhatsAppImportResult:
        """Parse messages stored in the DB that have not been processed yet."""
        total = WhatsAppImportResult()
        for message in self._whatsapp.list_messages(limit=200, unprocessed_only=True):
            group = self._whatsapp.get_group(message.group_id) if message.group_id else None
            source_name = f"WhatsApp: {group.name}" if group else "WhatsApp"
            jobs = self._parser.parse_text(
                message.message_text, source_name=source_name, audience=audience
            )
            saved_ids: list[int] = []
            if jobs:
                batch = self._jobs.save_many(jobs)
                saved_ids = list(batch.saved_job_ids)
                total.jobs_saved += batch.created
                total.duplicates += batch.duplicates
                total.saved_job_ids.extend(saved_ids)
                self._score(saved_ids)
            self._whatsapp.mark_processed(message.id, len(jobs))
            if message.group_id:
                self._whatsapp.touch_scan(message.group_id, jobs=len(jobs))
            total.messages += 1
            total.jobs_found += len(jobs)
        return total

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _score(self, job_ids: list[int]) -> None:
        if not job_ids:
            return
        matcher = self._matcher
        if matcher is None:
            try:
                from core.matcher import create_default_matcher

                matcher = create_default_matcher()
            except Exception:  # noqa: BLE001
                matcher = None
        if matcher is None or not matcher.cv_loaded:
            return
        for job in self._jobs.jobs_by_ids(job_ids):
            result = matcher.score(
                title=job.job_title or "",
                description=job.job_description or "",
                skills=job.skills_list,
                company=job.company_name or "",
                location=job.location or "",
            )
            if result.score is not None:
                self._jobs.update_match_score(job.id, result.score, result.rationale)
