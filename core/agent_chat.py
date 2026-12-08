"""In-app NOVA assistant (v5).

The assistant answers natural Roman-Urdu / English questions such as
"aaj kitni jobs aayi?", "kitni jobs 80% se upar mili?", "70 wali kaun si jobs
pending hain?", "kis company mein apply kiya?" and can start / stop monitoring.

Answers are grounded in the live SQLite records passed in by the dashboard
(``jobs``, ``applications``, ``notifications`` and ``email_history``). When
Gemini is configured, free-form questions get a natural-language reply that is
still restricted to those records; otherwise a deterministic summary is
returned.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from config.logging_config import get_logger
from integrations.gemini_client import GeminiClient, GeminiError


@dataclass
class AgentReply:
    """One assistant reply plus an optional dashboard action."""

    text: str
    action: str | None = None  # start_monitoring | stop_monitoring | run_cycle | check_responses | refresh


def _date(value) -> str:
    """Shorten an ISO timestamp to ``YYYY-MM-DD HH:MM``."""
    text = str(value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ")[:16]


def _score(value) -> str:
    return f"{float(value):.0f}%" if isinstance(value, (int, float)) else "—"


def _parse_dt(value):
    from datetime import datetime

    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        try:
            dt = dt.astimezone().replace(tzinfo=None)
        except Exception:
            dt = dt.replace(tzinfo=None)
    return dt


def datetime_time_label(hour: int, minute: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h = hour % 12 or 12
    return f"{h}:{minute:02d} {suffix}"


class AgentAssistant:
    """Rule-based assistant with an optional Gemini fallback."""

    def __init__(
        self,
        *,
        gemini: GeminiClient | None = None,
        agent_name: str = "NOVA",
    ) -> None:
        self._gemini = gemini
        self._name = agent_name or "NOVA"
        self._logger = get_logger("nova.agent_chat")

    # ------------------------------------------------------------------ #
    # Routing
    # ------------------------------------------------------------------ #
    def reply(self, message: str, context: dict) -> AgentReply:
        text = (message or "").strip()
        if not text:
            return AgentReply("Sir, kuch likhein — jaise *aaj kitni jobs aayi?* ya *monitoring on karo*.")

        lowered = text.lower()
        if self._matches(lowered, ("start", "chalu", "shuru", "on kro", "on kar", "monitoring on")):
            return AgentReply(
                "Theek hai sir — monitoring ON kar raha hoon. NOVA ab Gmail, WhatsApp aur "
                "authorized job sources scan karega aur 80%+ match par automatic apply karega.",
                action="start_monitoring",
            )
        if self._matches(lowered, ("stop", "band", "pause", "off kro", "off kar", "monitoring off", "rok")):
            return AgentReply(
                "Ji sir — monitoring OFF kar diya. Jab dobara chalu karna ho to ON kar dein.",
                action="stop_monitoring",
            )
        if self._matches(lowered, ("run now", "abhi chala", "abhi chal", "scan now", "cycle", "refresh now")):
            return AgentReply(
                "Abhi ek complete cycle chala raha hoon: Gmail + WhatsApp inbox + discovery "
                "+ CV matching + auto-apply.",
                action="run_cycle",
            )
        if self._matches(lowered, ("response", "reply", "jawab", "email aya", "inbox check")):
            return AgentReply(self._responses_text(context), action="check_responses")

        # --- Exact database questions (v5) ----------------------------- #
        if self._matches(lowered, ("cv upload", "cv bhej", "kahan cv", "where did you apply", "kahan apply")):
            return AgentReply(self._applications_text(context))
        if self._matches(lowered, ("80", "upar", "above", "high match", "strong match", "top match")):
            return AgentReply(self._high_match_text(context))
        if self._matches(lowered, ("manual", "job link", "link se", "no email")):
            return AgentReply(self._manual_text(context))
        if self._matches(lowered, ("email history", "processed email", "email aayi", "email aya", "inbox")):
            return AgentReply(self._email_history_text(context))
        if self._matches(lowered, ("notification", "alert", "notify")):
            return AgentReply(self._notifications_text(context))
        if self._matches(lowered, ("kab", "when", "timestamp", "time", "date", "kis waqt")):
            return AgentReply(self._timeline_text(context))

        if self._matches(lowered, ("approval", "pending", "confirm", "cancel", "kya karu", "kya karoon", "review")):
            return AgentReply(self._approvals_text(context))
        # Application questions are checked before the generic "kitne" counter,
        # otherwise "kitne apply kiye?" would be answered with today's job count.
        if self._matches(lowered, ("apply", "applied", "bheja", "cv bhej")):
            return AgentReply(self._applications_text(context))
        if self._matches(lowered, ("company", "companies", "kis company", "kaunsi company")):
            return AgentReply(self._applications_text(context))
        if self._matches(lowered, ("aaj", "today", "kitni", "kitne", "how many", "aaj ka")):
            return AgentReply(self._today_text(context))
        if self._matches(lowered, ("job", "konsi", "kaunsi", "latest", "which")):
            return AgentReply(self._jobs_text(context))
        if self._matches(lowered, ("status", "kya kar rahe", "what are you doing", "update", "haal")):
            return AgentReply(self._status_text(context))
        if self._matches(lowered, ("baje", "bajay", "am", "pm", "after", "baad", "subah", "dopahar", "shaam")) and self._matches(lowered, ("job", "aayi", "ayi", "mili", "found", "kaun", "konsi", "kaunsi")):
            return AgentReply(self._time_jobs_text(text, context))
        if self._matches(lowered, ("help", "madad", "commands", "kya kar sakte")):
            return AgentReply(self._help_text(context))
        if self._matches(lowered, ("salam", "assalam", "hello", "hi", "hey", "aoa")) and len(text) < 25:
            return AgentReply(
                f"Assalam o Alaikum sir! Main {self._name} hoon — aapka job hunter assistant. "
                "Poochhein: *aaj kitni jobs aayi?*, *kitni jobs 80% se upar mili?*, "
                "*70 wali kaun si jobs pending hain?* ya *monitoring on karo*."
            )

        gemini_reply = self._gemini_reply(text, context)
        if gemini_reply:
            return AgentReply(gemini_reply)
        return AgentReply(
            "Main ye samajh gaya: " + text + "\n\n" + self._status_text(context)
        )

    # ------------------------------------------------------------------ #
    # Deterministic answers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _matches(text: str, needles: tuple[str, ...]) -> bool:
        return any(needle in text for needle in needles)

    @staticmethod
    def _num(context: dict, key: str) -> int:
        try:
            return int(context.get(key, 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _status_text(self, context: dict) -> str:
        enabled = bool(context.get("monitoring_enabled"))
        state = "🟢 ON" if enabled else "⚪ OFF"
        return (
            f"**Monitoring:** {state}\n"
            f"**Aaj ki jobs:** {self._num(context, 'today_jobs')} "
            f"(total {self._num(context, 'total_jobs')})\n"
            f"**Applications:** {self._num(context, 'total_applications')} "
            f"(auto {self._num(context, 'auto_applied')})\n"
            f"**Pending review (70–79%):** {self._num(context, 'pending_approvals')} · "
            f"**Manual apply:** {self._num(context, 'manual_required')}\n"
            f"**Replies received:** {self._num(context, 'responses')}\n"
            f"**WhatsApp:** {self._num(context, 'whatsapp_groups')} group(s), "
            f"{self._num(context, 'whatsapp_jobs')} job(s)\n"
            f"**Auto-apply threshold:** {context.get('threshold', 80):.0f}%\n"
            f"**Last run:** {_date(context.get('last_run'))}"
        )

    def _today_text(self, context: dict) -> str:
        latest = context.get("latest_jobs") or []
        lines = [
            f"Aaj **{self._num(context, 'today_jobs')}** new job(s) mili hain.",
            f"Aaj auto-apply: **{self._num(context, 'auto_applied')}**, "
            f"pending review: **{self._num(context, 'pending_approvals')}**.",
        ]
        if latest:
            lines.append("\n**Latest jobs (live DB):**")
            for index, job in enumerate(latest[:5], start=1):
                lines.append(
                    f"{index}. {job.get('title') or 'Untitled'} — "
                    f"{job.get('company') or 'Unknown'} · {_score(job.get('match_score'))} "
                    f"· {job.get('status') or 'new'} · {_date(job.get('created_at'))}"
                )
        return "\n".join(lines)

    def _applications_text(self, context: dict) -> str:
        apps = context.get("applications") or []
        total = self._num(context, "total_applications")
        lines = [
            f"Ab tak **{total}** application(s) record hui hain.",
            f"• Automatic (80%+): **{self._num(context, 'auto_applied')}**",
            f"• Manual / approved: **{total - self._num(context, 'auto_applied')}**",
            f"• Pending review: **{self._num(context, 'pending_approvals')}**",
            f"• Replies: **{self._num(context, 'responses')}**",
        ]
        if apps:
            lines.append("\n**Exact application records:**")
            for app in apps[:8]:
                lines.append(
                    f"• {app.get('company') or 'Unknown company'} — "
                    f"{app.get('title') or 'Untitled role'} · {_score(app.get('score'))} "
                    f"· status: {app.get('status') or '—'} · {_date(app.get('date'))}"
                    + (f" · to {app.get('recipient')}" if app.get("recipient") else "")
                )
        else:
            lines.append("\nAbhi koi application record nahi hai.")
        return "\n".join(lines)

    def _high_match_text(self, context: dict) -> str:
        threshold = context.get("threshold", 80) or 80
        jobs = [
            job
            for job in (context.get("latest_jobs") or [])
            if isinstance(job.get("match_score"), (int, float))
            and float(job["match_score"]) >= float(threshold)
        ]
        if not jobs:
            return (
                f"Abhi **{threshold:.0f}%+** match wali koi job record nahi hai. "
                "Monitoring ON karein ya **Run full cycle** chalayein."
            )
        lines = [f"**{len(jobs)}** job(s) **{threshold:.0f}%+** match hain (live DB):"]
        for job in jobs[:8]:
            lines.append(
                f"• {job.get('company') or 'Unknown company'} — "
                f"{job.get('title') or 'Untitled role'} · {_score(job.get('match_score'))} "
                f"· {job.get('status') or 'new'} · {_date(job.get('created_at'))}"
            )
        lines.append(
            "\n80%+ jobs automatic apply hoti hain (email mojood ho to). "
            "Email na ho to **Mark as Applied** ke saath manual link diya jata hai."
        )
        return "\n".join(lines)

    def _approvals_text(self, context: dict) -> str:
        pending = context.get("pending_jobs") or []
        count = self._num(context, "pending_approvals")
        if not count:
            return "Abhi 70–79% review band mein koi job pending nahi hai. 80%+ matches automatic apply ho rahe hain."
        lines = [f"**{count}** job(s) 70–79% review band mein aap ke confirm ka intezaar kar rahi hain:"]
        for index, job in enumerate(pending[:8], start=1):
            lines.append(
                f"{index}. {job.get('company') or 'Unknown company'} — "
                f"{job.get('title') or 'Untitled role'} · {_score(job.get('match_score'))}"
                + (f" · {job.get('reason')}" if job.get("reason") else "")
                + (f" · {job.get('location')}" if job.get("location") else "")
            )
        lines.append("\nNotifications page par **Confirm & Apply** ya **Cancel** dabayein.")
        return "\n".join(lines)

    def _manual_text(self, context: dict) -> str:
        manual = context.get("manual_jobs") or []
        if not manual:
            return "Abhi 80%+ manual-apply wali koi job nahi hai."
        lines = [f"**{len(manual)}** strong match job(s) ka koi application email nahi mila:"]
        for job in manual[:8]:
            lines.append(
                f"• {job.get('company') or 'Unknown company'} — "
                f"{job.get('title') or 'Untitled role'} · {_score(job.get('match_score'))}"
                + (f" · {job.get('url')}" if job.get("url") else "")
            )
        lines.append("\nAuto-Apply page par **Open Job Link** se apply karein, phir **Mark as Applied** dabayein.")
        return "\n".join(lines)

    def _email_history_text(self, context: dict) -> str:
        rows = context.get("email_history") or []
        if not rows:
            return "Abhi koi processed email history nahi hai."
        lines = [f"Recent **{len(rows)}** processed email(s) (live DB):"]
        for row in rows[:8]:
            lines.append(
                f"• {row.get('subject') or 'Untitled'} — {row.get('sender') or 'Unknown sender'} "
                f"· status: {row.get('status') or '—'} · jobs: {row.get('jobs', 0)} "
                f"· {_date(row.get('received'))}"
            )
        return "\n".join(lines)

    def _notifications_text(self, context: dict) -> str:
        notes = context.get("notifications") or []
        if not notes:
            return "Abhi koi notification nahi hai."
        lines = [f"Recent **{len(notes)}** notification(s):"]
        for note in notes[:8]:
            state = "unread" if not note.get("is_read") else "read"
            lines.append(
                f"• [{note.get('category') or 'general'}] {note.get('title') or '—'} "
                f"· {state} · {_date(note.get('timestamp'))}"
            )
        return "\n".join(lines)

    def _timeline_text(self, context: dict) -> str:
        apps = context.get("applications") or []
        jobs = context.get("latest_jobs") or []
        lines = ["**Recent timeline (live DB):**"]
        for app in apps[:5]:
            lines.append(
                f"• Applied — {app.get('company') or 'Unknown'} · "
                f"{app.get('title') or 'Untitled'} · {_date(app.get('date'))} "
                f"· {app.get('status') or '—'}"
            )
        for job in jobs[:5]:
            lines.append(
                f"• Found — {job.get('company') or 'Unknown'} · "
                f"{job.get('title') or 'Untitled'} · {_score(job.get('match_score'))} "
                f"· {_date(job.get('created_at'))} · {job.get('status') or 'new'}"
            )
        return "\n".join(lines) if len(lines) > 1 else "Abhi koi timeline record nahi hai."

    def _responses_text(self, context: dict) -> str:
        count = self._num(context, "responses")
        if count:
            return f"Ji sir — **{count}** employer reply/replies mil chuki hain. Application History page par details dekhein."
        return "Abhi tak koi employer reply nahi aya. Main 'Check responses' chala raha hoon taake Gmail threads dobara check hon."

    def _jobs_text(self, context: dict) -> str:
        latest = context.get("latest_jobs") or []
        if not latest:
            return "Abhi database mein koi job nahi hai. Monitoring ON karein ya Job Search chalayein."
        lines = [f"Latest **{len(latest[:8])}** job(s) (live DB):"]
        for index, job in enumerate(latest[:8], start=1):
            lines.append(
                f"{index}. {job.get('company') or 'Unknown company'} — "
                f"{job.get('title') or 'Untitled role'} · {job.get('location') or '—'} "
                f"· {_score(job.get('match_score'))} · {job.get('status') or 'new'}"
            )
        return "\n".join(lines)

    def _help_text(self, context: dict) -> str:
        return (
            f"Main {self._name} hoon. Aap ye keh sakte hain:\n"
            "• *monitoring on karo* / *stop karo*\n"
            "• *aaj kitni jobs aayi?*\n"
            "• *kitni jobs 80% se upar mili?*\n"
            "• *70 wali kaun si jobs pending hain?*\n"
            "• *kis company mein apply kiya?*\n"
            "• *email history dikhao* / *notifications dikhao*\n"
            "• *kab kya hua?* — recent timeline\n"
            "• *run now* — poora cycle abhi chalayein\n"
            "• *help* — ye list dobara dekhein"
        )

    def _parse_hour_filter(self, message: str):
        """Return (hour_24, minute) from a natural query like '10 baje ke baad'."""
        import re

        lowered = (message or "").lower()
        match = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lowered)
        if not match:
            return None
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        ampm = (match.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if not ampm and "baj" in lowered and 1 <= hour <= 7:
            hour += 12
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
        return None

    def _time_jobs_text(self, message: str, context: dict) -> str:
        parsed = self._parse_hour_filter(message)
        if not parsed:
            return self._jobs_text(context)
        hour, minute = parsed
        cutoff_label = datetime_time_label(hour, minute)
        jobs = context.get("latest_jobs") or []
        matched = []
        from datetime import datetime as _dt

        today = _dt.now().date()
        for job in jobs:
            when = _parse_dt(job.get("created_at"))
            if when is None:
                continue
            if when.date() != today:
                continue
            if (when.hour, when.minute) >= (hour, minute):
                matched.append(job)
        if not matched:
            return f"**{cutoff_label}** ke baad koi job record nahi mili (live DB)."
        lines = [f"**{cutoff_label}** ke baad **{len(matched)}** job(s) aayi/mili hain (live DB):"]
        for index, job in enumerate(matched[:10], start=1):
            lines.append(
                f"{index}. {job.get('company') or 'Unknown company'} — {job.get('title') or 'Untitled role'} "
                f"· {_score(job.get('match_score'))} · {_date(job.get('created_at'))} · {job.get('status') or 'new'}"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    # Optional Gemini fallback (still grounded in the live records)
    # ------------------------------------------------------------------ #
    def _gemini_reply(self, message: str, context: dict) -> str | None:
        if self._gemini is None or not getattr(self._gemini, "is_configured", False):
            return None
        records = {
            "applications": context.get("applications", []),
            "pending_jobs": context.get("pending_jobs", []),
            "manual_jobs": context.get("manual_jobs", []),
            "latest_jobs": context.get("latest_jobs", []),
            "email_history": context.get("email_history", []),
            "notifications": context.get("notifications", []),
        }
        prompt = (
            f"You are {self._name}, a job-hunting assistant for Adil. Answer in a mix of "
            "Roman Urdu and English, briefly and helpfully. Use ONLY the live records "
            "below; never invent numbers, companies, titles, scores or timestamps. "
            "When asked about a company or role, quote the exact value from the records.\n\n"
            f"LIVE STATS:\n{self._status_text(context)}\n\n"
            f"LIVE RECORDS (JSON):\n{json.dumps(records, default=str)[:12000]}\n\n"
            f"USER: {message}\nASSISTANT:"
        )
        try:
            return self._gemini.generate_text(prompt, temperature=0.2)
        except GeminiError as exc:
            self._logger.info("Gemini chat fallback failed: %s", exc)
            return None
