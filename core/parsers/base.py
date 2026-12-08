"""Shared base class and helpers for job-alert email parsers.

The base class implements a platform-agnostic strategy:

1. Enumerate candidate *job links* (anchors whose href matches ``job_url_re``).
2. For each link, isolate the smallest surrounding container that holds only
   that job ("single-job container").
3. Extract title / company / location from the container, then enrich with
   salary, employment type, application email and required skills.

Subclasses only need to declare ``platform`` and ``job_url_re``.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from core.extractors import (
    clean_text,
    extract_application_email,
    extract_employment_type,
    extract_salary,
    html_to_text,
    looks_like_salary,
)
from core.models import ParsedJob, RawEmail
from core.normalizer import normalize_url
from core.skills import extract_skills

# Separators observed between company and location in job-alert emails.
_SEPARATORS = (" · ", "·", " – ", " - ", " | ")

# Lines that are UI labels / greetings, never a job title.
_LABEL_RE = re.compile(
    r"^(view|see|apply|browse|show|open|new jobs?|jobs? for you|recommended|"
    r"unsubscribe|update your|job alert|top job picks?)\b",
    re.IGNORECASE,
)

# A line whose left-hand side is an employment mode, not a company name.
_COMPANY_SKIP_RE = re.compile(
    r"^(full[\s-]?time|part[\s-]?time|contract|contractor|temporary|temp|"
    r"internship|freelance|remote|hybrid|on[\s-]?site|onsite)\b",
    re.IGNORECASE,
)

_GENERIC_TITLES = {
    "", "view", "view job", "view job:", "apply", "apply now", "see job",
    "see more", "learn more", "see all jobs",
}


def split_company_location(line: str) -> tuple[str, str]:
    """Split a "company · location" style line into ``(company, location)``."""
    line = (line or "").strip()
    if not line:
        return "", ""

    if "·" in line:
        parts = [part.strip() for part in line.split("·") if part.strip()]
        if len(parts) >= 2:
            return parts[0], parts[1]
        if parts:
            return parts[0], ""

    for separator in (" – ", " - ", " | "):
        if separator in line:
            left, _, right = line.partition(separator)
            if left.strip():
                return left.strip(), right.strip()

    lower = line.lower()
    if " at " in lower:
        index = lower.rfind(" at ")
        left, right = line[:index].strip(), line[index + 4:].strip()
        if left:
            return left, right

    return "", line


class BaseJobParser:
    """Base class for platform-specific alert parsers.

    Subclasses declare ``platform`` and ``job_url_re``; the parsing strategy is
    shared and platform-agnostic.
    """

    platform: str = "Unknown"
    job_url_re: re.Pattern[str] = re.compile(r"(?!)")  # matches nothing by default

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def parse(self, email: RawEmail) -> list[ParsedJob]:
        """Extract every job found in ``email`` (HTML first, then plain text)."""
        jobs: list[ParsedJob] = []
        if email.html_body and email.html_body.strip():
            jobs = self._parse_html(email)
        if not jobs and email.text_body and email.text_body.strip():
            jobs = self._parse_text(email)
        return [job for job in jobs if job.is_meaningful()]

    # ------------------------------------------------------------------ #
    # HTML parsing
    # ------------------------------------------------------------------ #
    def _parse_html(self, email: RawEmail) -> list[ParsedJob]:
        soup = BeautifulSoup(email.html_body or "", "html.parser")
        anchors = [
            anchor
            for anchor in soup.find_all("a", href=True)
            if self.job_url_re.search(anchor["href"])
        ]

        jobs: list[ParsedJob] = []
        seen: set[str] = set()
        for anchor in anchors:
            href = anchor["href"].strip()
            canonical = normalize_url(href)
            if canonical in seen:
                continue
            seen.add(canonical)

            container = self._single_job_container(anchor, anchors)
            block_text = self._container_text(container)
            title = self._title_from(anchor, container)
            company, location = self._company_location_from_block(block_text, title)

            jobs.append(
                self._build_job(
                    email,
                    title=title,
                    company=company,
                    location=location,
                    url=href,
                    description=block_text,
                    block_text=block_text,
                )
            )
        return jobs

    def _single_job_container(self, anchor, anchors):
        """Return the largest ancestor of ``anchor`` containing only one job link."""
        best = anchor
        for parent in anchor.parents:
            if getattr(parent, "name", None) in ("body", "html", "[document]"):
                break
            contained = [
                a for a in parent.find_all("a", href=True) if self.job_url_re.search(a["href"])
            ]
            if len(contained) <= 1:
                best = parent
            else:
                break
        return best

    def _container_text(self, container) -> str:
        if container is None:
            return ""
        return clean_text(container.get_text("\n", strip=True))

    def _title_from(self, anchor, container) -> str:
        text = clean_text(anchor.get_text(" ", strip=True)).replace("\n", " ").strip()
        if self._looks_like_title(text):
            return text
        if container is not None:
            for tag in container.find_all(["h1", "h2", "h3", "h4", "strong", "b"]):
                candidate = clean_text(tag.get_text(" ", strip=True)).replace("\n", " ").strip()
                if self._looks_like_title(candidate):
                    return candidate
        return text

    @staticmethod
    def _looks_like_title(text: str) -> bool:
        normalised = (text or "").strip().lower()
        return bool(normalised) and normalised not in _GENERIC_TITLES and 2 < len(text) <= 180

    def _company_location_from_block(self, block_text: str, title: str) -> tuple[str, str]:
        lines = [line.strip() for line in (block_text or "").split("\n") if line.strip()]
        title_lower = (title or "").strip().lower()
        candidates = [line for line in lines if line.lower() != title_lower]

        for line in candidates:
            if looks_like_salary(line):
                continue
            if any(separator in line for separator in _SEPARATORS):
                company, location = split_company_location(line)
                if company and not _COMPANY_SKIP_RE.match(company):
                    return company, location

        # Fallback: assume the first two clean lines are company then location.
        clean_candidates = [line for line in candidates if not looks_like_salary(line)]
        if len(clean_candidates) >= 2:
            return clean_candidates[0], clean_candidates[1]
        if clean_candidates:
            return clean_candidates[0], ""
        return "", ""

    # ------------------------------------------------------------------ #
    # Plain-text parsing
    # ------------------------------------------------------------------ #
    def _parse_text(self, email: RawEmail) -> list[ParsedJob]:
        text = email.text_body or ""
        matches = list(self.job_url_re.finditer(text))
        jobs: list[ParsedJob] = []
        seen: set[str] = set()

        for index, match in enumerate(matches):
            url = match.group(0)
            canonical = normalize_url(url)
            if canonical in seen:
                continue
            seen.add(canonical)

            start = matches[index - 1].end() if index > 0 else 0
            block = text[start:match.start()]
            block_text = clean_text(block)
            title, company, location = self._parse_text_block(block)

            jobs.append(
                self._build_job(
                    email,
                    title=title,
                    company=company,
                    location=location,
                    url=url,
                    description=block_text,
                    block_text=block_text,
                )
            )
        return jobs

    def _parse_text_block(self, block: str) -> tuple[str, str, str]:
        lines = [line.strip() for line in (block or "").splitlines() if line.strip()]
        lines = [line for line in lines if not self.job_url_re.search(line)]
        lines = [line for line in lines if not _LABEL_RE.match(line)]

        if not lines:
            return "", "", ""

        filtered = [line for line in lines if not looks_like_salary(line)] or lines

        # Case A: a "company · location" line exists -> title is the line above it.
        for index in range(len(filtered) - 1, -1, -1):
            if any(separator in filtered[index] for separator in _SEPARATORS):
                company, location = split_company_location(filtered[index])
                if company and not _COMPANY_SKIP_RE.match(company):
                    title = filtered[index - 1] if index - 1 >= 0 else ""
                    return title, company, location

        # Case B: no separator -> assume title, company, location on separate lines.
        if len(filtered) >= 3:
            return filtered[-3], filtered[-2], filtered[-1]
        if len(filtered) == 2:
            return filtered[-2], filtered[-1], ""
        return filtered[-1], "", ""

    # ------------------------------------------------------------------ #
    # Shared helpers
    # ------------------------------------------------------------------ #
    def _full_text(self, email: RawEmail) -> str:
        if email.text_body and email.text_body.strip():
            return email.text_body
        if email.html_body:
            return html_to_text(email.html_body)
        return ""

    def _build_job(
        self,
        email: RawEmail,
        *,
        title: str,
        company: str,
        location: str,
        url: str,
        description: str,
        block_text: str,
    ) -> ParsedJob:
        full_text = self._full_text(email)
        combined = f"{title}\n{block_text}\n{description}"

        application_email = extract_application_email(block_text, full_text)

        job = ParsedJob(
            job_title=clean_text(title).replace("\n", " ").strip(),
            company_name=clean_text(company).replace("\n", " ").strip(),
            location=clean_text(location).replace("\n", " ").strip(),
            job_description=clean_text(description),
            job_url=url.strip(),
            application_email=application_email,
            salary=extract_salary(block_text) or extract_salary(full_text),
            employment_type=extract_employment_type(block_text) or extract_employment_type(full_text),
            required_skills=extract_skills(combined),
            source_platform=self.platform,
            email_date=email.date,
            gmail_message_id=email.message_id,
            gmail_thread_id=email.thread_id,
            email_subject=email.subject,
            email_sender=email.sender,
        )
        return job
