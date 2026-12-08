"""Gmail reply watcher: detects interview/positive recruiter replies (v7).

Runs inside the monitoring cycle. It searches Gmail for recent inbox replies
that look like interview/assessment/positive responses, classifies them with
Gemini (fallback heuristic), and emits a high-priority notification + desktop
toast + voice alert.

It is best-effort: missing Gmail credentials, API errors, or Gemini failures
never crash the monitoring loop.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from config.logging_config import get_logger
from integrations.desktop_notifier import send_desktop_notification

POSITIVE_KEYWORDS = (
    "interview",
    "shortlisted",
    "shortlist",
    "assessment",
    "test",
    "call",
    "meeting",
    "schedule",
    "congratulations",
    "next round",
    "offer",
    "selected",
    "screening",
)

NEGATIVE_KEYWORDS = (
    "regret",
    "unfortunately",
    "not moving forward",
    "not selected",
    "rejected",
    "position has been filled",
)


@dataclass
class ReplyFinding:
    message_id: str
    thread_id: str = ""
    sender: str = ""
    subject: str = ""
    snippet: str = ""
    classification: str = "other"  # interview|positive|assessment|rejection|other
    company: str = ""
    role: str = ""
    details: str = ""


class ReplyWatcher:
    def __init__(self, gmail_client, notifications_repo, history_repo, *, settings=None, gemini=None):
        self._gmail = gmail_client
        self._notifications = notifications_repo
        self._history = history_repo
        self._settings = settings
        self._gemini = gemini
        self._logger = get_logger("nova.reply_watcher")

    def check(self, *, max_results: int = 10) -> list[ReplyFinding]:
        """Scan Gmail for interview/positive replies and notify once per message."""
        if self._gmail is None:
            return []
        seen = self._seen_ids()
        query = "in:inbox newer_than:14d (interview OR shortlisted OR assessment OR congratulations OR offer OR schedule OR meeting)"
        try:
            message_ids = self._gmail.list_message_ids(query, max_results=max_results)
        except Exception as exc:  # noqa: BLE001
            self._logger.info("Reply watcher list failed: %s", exc)
            return []

        findings: list[ReplyFinding] = []
        for message_id in message_ids:
            if message_id in seen:
                continue
            try:
                email = self._gmail.get_email(message_id)
            except Exception as exc:  # noqa: BLE001
                self._logger.info("Reply watcher fetch failed for %s: %s", message_id, exc)
                continue
            finding = self._classify(message_id=message_id, email=email)
            seen.add(message_id)
            if finding.classification in {"interview", "positive", "assessment"}:
                self._notify(finding)
                findings.append(finding)
            elif finding.classification == "rejection":
                self._notify_rejection(finding)
                findings.append(finding)
        self._save_seen_ids(seen)
        return findings

    def _classify(self, *, message_id: str, email) -> ReplyFinding:
        subject = getattr(email, "subject", "") or ""
        sender = getattr(email, "sender", "") or ""
        snippet = getattr(email, "snippet", "") or ""
        body = (getattr(email, "text_body", None) or getattr(email, "html_body", None) or "")[:4000]
        text = f"Subject: {subject}\nFrom: {sender}\nSnippet: {snippet}\nBody:\n{body}"

        result = self._classify_with_gemini(text)
        if result is None:
            result = self._classify_heuristic(text)

        return ReplyFinding(
            message_id=message_id,
            thread_id=getattr(email, "thread_id", "") or "",
            sender=sender,
            subject=subject,
            snippet=snippet,
            classification=result.get("classification", "other"),
            company=result.get("company", "") or self._guess_company(sender, subject),
            role=result.get("role", "") or "",
            details=result.get("details", "") or snippet,
        )

    def _classify_with_gemini(self, text: str) -> dict | None:
        gemini = self._gemini
        if gemini is None or not getattr(gemini, "is_configured", False):
            return None
        prompt = (
            "Classify this recruiter/job email. Return JSON only with keys: "
            "classification (interview|positive|assessment|rejection|other), "
            "company, role, details (short summary including date/time/meeting link if present). "
            "Use only evidence from the email.\n\n" + text[:6000]
        )
        try:
            raw = gemini.generate_text(prompt, temperature=0.1)
            # best-effort JSON extraction
            start = raw.find("{")
            end = raw.rfind("}")
            if start == -1 or end == -1:
                return None
            return json.loads(raw[start:end + 1])
        except Exception:
            return None

    @staticmethod
    def _classify_heuristic(text: str) -> dict:
        lowered = text.lower()
        classification = "other"
        if any(k in lowered for k in NEGATIVE_KEYWORDS):
            classification = "rejection"
        if any(k in lowered for k in ("assessment", "test", "assignment", "coding challenge")):
            classification = "assessment"
        if any(k in lowered for k in ("interview", "shortlisted", "schedule", "meeting", "call", "next round", "congratulations", "offer", "selected")):
            classification = "interview" if "interview" in lowered or "meeting" in lowered or "schedule" in lowered or "call" in lowered else "positive"
        return {"classification": classification, "company": "", "role": "", "details": text[:300]}

    @staticmethod
    def _guess_company(sender: str, subject: str) -> str:
        if "@" in sender:
            domain = sender.split("@")[-1].split(">")[0].strip()
            name = domain.split(".")[0]
            if name and name.lower() not in {"gmail", "yahoo", "outlook", "hotmail"}:
                return name.capitalize()
        return ""

    def _notify(self, finding: ReplyFinding) -> None:
        company = finding.company or "A company"
        role = finding.role or "the role"
        body = (
            f"Congratulations Muhammad Adil! {company} ne aap ko {role} ke interview/next step ke liye bulaya hai!"
        )
        if finding.details:
            body += f" Details: {finding.details[:300]}"
        try:
            self._notifications.add(
                title="NOVA Job Hunter — Congratulations! Interview Invite",
                description=body,
                category="interview",
                related_item_id=None,
            )
        except Exception:
            pass
        try:
            send_desktop_notification(
                title="NOVA Job Hunter — Congratulations! Interview Invite",
                message=body[:240],
                url=getattr(self._settings, "dashboard_url", "http://localhost:8501"),
                enabled=bool(getattr(self._settings, "notify_desktop_enabled", True)),
            )
        except Exception:
            pass

    def _notify_rejection(self, finding: ReplyFinding) -> None:
        company = finding.company or "A company"
        role = finding.role or "the role"
        try:
            self._notifications.add(
                title=f"Recruiter reply — {company}",
                description=f"{company} replied about {role}. Status: rejection/other. {finding.details[:250]}",
                category="response",
                related_item_id=None,
            )
        except Exception:
            pass

    def _seen_ids(self) -> set[str]:
        raw = self._history.get_state("reply_watcher_seen_ids") or "[]"
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return {str(x) for x in data[-500:]}
        except Exception:
            pass
        return set()

    def _save_seen_ids(self, ids: set[str]) -> None:
        try:
            self._history.set_state("reply_watcher_seen_ids", json.dumps(sorted(ids)[-500:]))
        except Exception:
            pass
