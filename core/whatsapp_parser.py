"""WhatsApp chat -> job postings parser (v5).

WhatsApp has **no official API for reading personal group chats**, so NOVA does
not scrape or log into WhatsApp. Instead the user exports a chat (or pastes the
text) and this parser extracts job posts from it. The extracted data is treated
exactly like any other source: validated, de-duplicated and scored against the
CV before anything is stored or applied to.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.categories import OTHERS_CATEGORIES, detect_category, is_remote_job
from core.extractors import clean_text, extract_application_email, extract_salary
from core.models import ParsedJob
from core.skills import extract_skills

# Lines that start a WhatsApp message, e.g.
#   [12/04/26, 3:45:12 PM] Ali: Hiring ...
#   12/4/26, 3:45 PM - Ali: Hiring ...
_MESSAGE_HEADER_RE = re.compile(
    r"^\[?(?P<date>\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}),?\s+"
    r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM)?)\]?\s*[-\u2013]?\s*"
    r"(?P<sender>[^:\n]{1,80}):\s*(?P<body>.*)$",
    re.IGNORECASE | re.MULTILINE,
)

_JOB_SIGNAL_RE = re.compile(
    r"\b(hiring|vacancy|vacancies|job|jobs|position|positions|opening|openings|"
    r"required|require|looking for|apply|application|cv|resume|salary|"
    r"full[\s-]?time|part[\s-]?time|internship|experience)\b",
    re.IGNORECASE,
)

_CONTACT_SIGNAL_RE = re.compile(
    r"(@|\+?\d[\d\s\-]{8,}\d|https?://|www\.|karachi|lahore|islamabad|"
    r"rawalpindi|pakistan|remote|salary|pkr|rs\.?\s*\d)",
    re.IGNORECASE,
)

_TITLE_RE = re.compile(
    r"(?:job\s*title|position|role|vacancy|hiring|required|looking for|"
    r"we\s+are\s+hiring)\s*[:\-]?\s*(.+)",
    re.IGNORECASE,
)

_COMPANY_RE = re.compile(
    r"(?:company|organization|organisation|employer)\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)

_LOCATION_RE = re.compile(
    r"(?:location|city|based in|job location)\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)

_PHONE_RE = re.compile(r"(?:\+92|0092|0)\s?\d{3}[\s\-]?\d{7}\b|\+?\d{10,15}\b")
_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)

_CITY_RE = re.compile(
    r"\b(karachi|lahore|islamabad|rawalpindi|faisalabad|multan|peshawar|"
    r"quetta|hyderabad|sialkot|gujranwala|bahawalpur|sukkur)\b",
    re.IGNORECASE,
)

_REMOTE_RE = re.compile(r"\b(remote|work from home|wfh|anywhere)\b", re.IGNORECASE)

_NOISE_LINES = {
    "thanks", "thank you", "ok", "okay", "good morning", "good evening",
    "good afternoon", "salam", "assalam o alaikum", "jazakallah", "shukriya",
}


@dataclass
class WhatsAppMessage:
    """One chat message extracted from an export / paste."""

    sender: str = ""
    text: str = ""
    received_at: datetime | None = None


def split_messages(raw_text: str) -> list[WhatsAppMessage]:
    """Split an exported chat (or plain paste) into individual messages."""
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    matches = list(_MESSAGE_HEADER_RE.finditer(text))
    if matches:
        messages: list[WhatsAppMessage] = []
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            body = (match.group("body") + "\n" + text[start:end]).strip()
            messages.append(
                WhatsAppMessage(
                    sender=(match.group("sender") or "").strip(),
                    text=body,
                    received_at=_parse_date(match.group("date"), match.group("time")),
                )
            )
        return messages

    # Plain paste: blank-line separated blocks, or the whole text as one block.
    blocks = [block.strip() for block in re.split(r"\n\s*\n", text) if block.strip()]
    return [WhatsAppMessage(text=block) for block in blocks]


def _parse_date(date_text: str, time_text: str) -> datetime | None:
    for fmt in ("%d/%m/%y %I:%M %p", "%d/%m/%Y %I:%M %p", "%m/%d/%y %I:%M %p",
                "%d/%m/%y %H:%M", "%d/%m/%Y %H:%M", "%m/%d/%y %H:%M"):
        try:
            return datetime.strptime(f"{date_text} {time_text.upper()}", fmt)
        except ValueError:
            continue
    return None


def looks_like_job(text: str) -> bool:
    """Return ``True`` when a message looks like a job post."""
    cleaned = clean_text(text)
    lowered = cleaned.lower()
    if len(cleaned) < 25 or lowered in _NOISE_LINES:
        return False
    if not _JOB_SIGNAL_RE.search(cleaned):
        return False
    # Require at least one contact / location / salary signal so ordinary
    # chatter ("I got a new job") is not stored as a vacancy.
    return bool(_CONTACT_SIGNAL_RE.search(cleaned))


def _first_line(text: str) -> str:
    for line in text.split("\n"):
        stripped = line.strip(" \t-•*#")
        if stripped:
            return stripped
    return ""


def _extract_title(text: str) -> str:
    match = _TITLE_RE.search(text)
    candidate = match.group(1) if match else _first_line(text)
    # Cut at the end of the first sentence / clause.
    candidate = re.split(r"(?<=[A-Za-z0-9])[.!?]\s", candidate, maxsplit=1)[0]
    candidate = re.split(r"\s+(?:at|@)\s+", candidate, maxsplit=1, flags=re.IGNORECASE)[0]
    candidate = re.split(r"\s+(?:in|based in)\s+", candidate, maxsplit=1, flags=re.IGNORECASE)[0]
    candidate = re.split(r"\s+[|\-–]\s+", candidate, maxsplit=1)[0]
    candidate = re.split(r"\s*[•·]\s*", candidate, maxsplit=1)[0]
    candidate = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", candidate)
    candidate = re.sub(r"^(?:we\s+are\s+|we're\s+)?(?:hiring|looking\s+for|required?)\s+", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"^(?:a|an|the)\s+", "", candidate, flags=re.IGNORECASE)
    candidate = clean_text(candidate).strip(" .,:;-")
    return candidate[:160]


def _extract_company(text: str) -> str:
    match = _COMPANY_RE.search(text)
    if match:
        return clean_text(match.group(1)).strip(" .,:;-")[:160]
    at_match = re.search(r"\s+(?:at|@)\s+([A-Z][^\n,;!|]{2,70})", text)
    if at_match:
        value = re.split(r"[.]\s", at_match.group(1), maxsplit=1)[0]
        value = _CITY_RE.split(value, maxsplit=1)[0]
        return clean_text(value).strip(" .,:;-")[:160]
    return ""


def _extract_location(text: str) -> str:
    match = _LOCATION_RE.search(text)
    if match:
        return clean_text(match.group(1)).strip(" .,:;-")[:160]
    city = _CITY_RE.search(text)
    if city:
        name = city.group(1).title()
        if "pakistan" in text.lower():
            return f"{name}, Pakistan"
        return name
    if _REMOTE_RE.search(text):
        return "Remote"
    return ""


def _extract_salary(text: str) -> str:
    for line in text.split("\n"):
        if re.search(r"\b(salary|pay|compensation|pkr|rs\.?)\b", line, re.IGNORECASE):
            value = extract_salary(line)
            return value or clean_text(line)[:120]
    return extract_salary(text)


def _extract_phone(text: str) -> str:
    match = _PHONE_RE.search(text)
    return match.group(0).strip() if match else ""


def _extract_url(text: str) -> str:
    match = _URL_RE.search(text)
    return match.group(0).rstrip(".,)") if match else ""


def parse_job_message(
    text: str,
    *,
    source_name: str = "WhatsApp",
    audience: str = "self",
    received_at: datetime | None = None,
) -> ParsedJob | None:
    """Parse one message into a :class:`ParsedJob` (or ``None``)."""
    cleaned = clean_text(text)
    if not looks_like_job(cleaned):
        return None

    title = _extract_title(cleaned)
    if not title:
        return None

    email = extract_application_email(cleaned)
    phone = _extract_phone(cleaned)
    url = _extract_url(cleaned)
    location = _extract_location(cleaned)
    company = _extract_company(cleaned)
    salary = _extract_salary(cleaned)
    remote = bool(_REMOTE_RE.search(cleaned)) or is_remote_job(location, title, cleaned)
    category = detect_category(title, cleaned)

    # Roles like Office Boy / Driver / Guard are "jobs for others" unless the
    # caller explicitly asked for a self application. They are never auto-applied.
    if audience == "self" and category in OTHERS_CATEGORIES:
        audience = "other"

    description = cleaned
    if phone and phone not in description:
        description = f"{description}\nPhone: {phone}"

    job = ParsedJob(
        job_title=title,
        company_name=company,
        location=location,
        job_description=description,
        job_url=url,
        application_email=email,
        required_skills=extract_skills(f"{title}\n{cleaned}"),
        salary=salary,
        employment_type=_employment_type(cleaned),
        source_platform="WhatsApp",
        email_date=received_at,
        job_category=category,
        is_remote=remote,
        discovery_source=source_name,
        audience=audience,
    )
    return job if job.is_meaningful() else None


def _employment_type(text: str) -> str:
    lowered = text.lower()
    if "part time" in lowered or "part-time" in lowered:
        return "Part-time"
    if "full time" in lowered or "full-time" in lowered:
        return "Full-time"
    if "intern" in lowered:
        return "Internship"
    if "contract" in lowered:
        return "Contract"
    return ""


class WhatsAppParser:
    """Parses an exported chat / pasted text into job postings."""

    def parse_text(
        self,
        raw_text: str,
        *,
        source_name: str = "WhatsApp",
        audience: str = "self",
    ) -> list[ParsedJob]:
        jobs: list[ParsedJob] = []
        for message in split_messages(raw_text):
            job = parse_job_message(
                message.text,
                source_name=source_name,
                audience=audience,
                received_at=message.received_at,
            )
            if job is not None:
                jobs.append(job)
        return jobs

    def parse_file(
        self, path: str | Path, *, source_name: str = "WhatsApp", audience: str = "self"
    ) -> list[ParsedJob]:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        return self.parse_text(text, source_name=source_name, audience=audience)


def build_share_text(job) -> str:
    """Build a WhatsApp-shareable description for a job row."""
    title = getattr(job, "job_title", "") or getattr(job, "Title", "") or "Job"
    company = getattr(job, "company_name", "") or getattr(job, "Company", "") or ""
    location = getattr(job, "location", "") or getattr(job, "Location", "") or ""
    salary = getattr(job, "salary", "") or getattr(job, "Salary", "") or ""
    url = getattr(job, "job_url", "") or getattr(job, "URL", "") or ""
    email = getattr(job, "application_email", "") or getattr(job, "Apply Email", "") or ""

    lines = [f"*{title}*"]
    if company:
        lines.append(f"Company: {company}")
    if location:
        lines.append(f"Location: {location}")
    if salary:
        lines.append(f"Salary: {salary}")
    if email:
        lines.append(f"Apply: {email}")
    if url:
        lines.append(f"Link: {url}")
    return "\n".join(lines)
