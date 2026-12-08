"""Email parser orchestrator: platform detection + parser dispatch."""

from __future__ import annotations

from core.models import PLATFORM_INDEED, PLATFORM_LINKEDIN, PLATFORM_UNKNOWN, ParsedJob, RawEmail
from core.parsers.base import BaseJobParser
from core.parsers.indeed import IndeedJobParser
from core.parsers.linkedin import LinkedInJobParser
from core.parsers.generic import BaytJobParser, GlassdoorJobParser, MustakbilJobParser, RozeeJobParser

_LINKEDIN_BODY_HINTS = ("linkedin.com/jobs/view", "linkedin.com/comm/jobs/view")
_INDEED_BODY_HINTS = ("indeed.com/viewjob", "indeed.com/rc/clk", "indeed.com/m/viewjob", "jk=")
_ROZEE_BODY_HINTS = ("rozee.pk/job", "rozee.pk/jobs", "rozee.pk")
_MUSTAKBIL_BODY_HINTS = ("mustakbil.com/job", "mustakbil.com/jobs", "mustakbil.com")
_BAYT_BODY_HINTS = ("bayt.com/en/", "bayt.com/")
_GLASSDOOR_BODY_HINTS = ("glassdoor.com/job", "glassdoor.com/partner/joblisting", "glassdoor.com/")


class EmailParser:
    """Detect the source platform of an alert email and parse it accordingly."""

    def __init__(self, parsers: list[BaseJobParser] | None = None) -> None:
        parsers = parsers or [
            LinkedInJobParser(),
            IndeedJobParser(),
            RozeeJobParser(),
            MustakbilJobParser(),
            BaytJobParser(),
            GlassdoorJobParser(),
        ]
        self._parsers: dict[str, BaseJobParser] = {parser.platform: parser for parser in parsers}

    def parser_for(self, platform: str) -> BaseJobParser | None:
        return self._parsers.get(platform)

    def detect_platform(self, email: RawEmail) -> str:
        """Identify source platform (LinkedIn/Indeed/Rozee/Mustakbil/Bayt/Glassdoor)."""
        sender = (email.sender or "").lower()

        if "linkedin" in sender:
            return PLATFORM_LINKEDIN
        if "indeed" in sender:
            return PLATFORM_INDEED
        if "rozee" in sender:
            return "Rozee.pk"
        if "mustakbil" in sender:
            return "Mustakbil"
        if "bayt" in sender:
            return "Bayt.com"
        if "glassdoor" in sender:
            return "Glassdoor"

        body = f"{email.text_body or ''}\n{email.html_body or ''}".lower()
        subject = (email.subject or "").lower()
        hay = body + "\n" + subject
        if any(hint in body for hint in _LINKEDIN_BODY_HINTS):
            return PLATFORM_LINKEDIN
        if any(hint in body for hint in _INDEED_BODY_HINTS) and "indeed.com" in body:
            return PLATFORM_INDEED
        if any(hint in hay for hint in _ROZEE_BODY_HINTS) and "rozee" in hay:
            return "Rozee.pk"
        if any(hint in hay for hint in _MUSTAKBIL_BODY_HINTS) and "mustakbil" in hay:
            return "Mustakbil"
        if any(hint in hay for hint in _BAYT_BODY_HINTS) and "bayt" in hay:
            return "Bayt.com"
        if any(hint in hay for hint in _GLASSDOOR_BODY_HINTS) and "glassdoor" in hay:
            return "Glassdoor"

        return PLATFORM_UNKNOWN

    def parse_email(self, email: RawEmail) -> tuple[str, list[ParsedJob]]:
        """Return ``(platform, jobs)`` for a single email."""
        platform = self.detect_platform(email)
        parser = self._parsers.get(platform)
        if parser is None:
            return platform, []
        return platform, parser.parse(email)
