"""Low-level field extractors shared by all email parsers.

Every function treats its input as *untrusted* text: it only reads strings and
applies regular expressions - no evaluation, no HTML/JS execution.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# Domains / patterns that never represent a job application address.
_NON_APPLICATION_PATTERN = re.compile(
    r"(linkedin\.com|indeed\.com|glassdoor\.com|noreply|no-reply|donotreply|"
    r"do-not-reply|notifications?@|alerts?@|bounce|mailer|support@|"
    r"example\.com|\.png|\.jpg)",
    re.IGNORECASE,
)

_SALARY_PATTERNS = (
    re.compile(
        r"[$\u20ac\u00a3\u20b9]\s?\d[\d,]*(?:\.\d+)?\s?(?:-|\u2013|to)\s?[$\u20ac\u00a3\u20b9]?\s?\d[\d,]*(?:\.\d+)?"
        r"(?:\s*(?:an?|per|/)\s*(?:year|yr|annum|hour|hr|month|mo))?",
        re.IGNORECASE,
    ),
    re.compile(
        r"[$\u20ac\u00a3\u20b9]\s?\d[\d,]*(?:\.\d+)?\s*(?:an?|per|/)\s*(?:year|yr|annum|hour|hr|month|mo)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\d{2,3}[,\.]?\d{3}\s?(?:-|\u2013|to)\s?\d{2,3}[,\.]?\d{3}\s?(?:a year|per year|annually|a month)",
        re.IGNORECASE,
    ),
)

_EMPLOYMENT_TYPE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Full-time", re.compile(r"\bfull[\s-]?time\b", re.IGNORECASE)),
    ("Part-time", re.compile(r"\bpart[\s-]?time\b", re.IGNORECASE)),
    ("Contract", re.compile(r"\b(contract|contractor|contractual|c2c|fixed[\s-]?term)\b", re.IGNORECASE)),
    ("Temporary", re.compile(r"\b(temp|temporary)\b", re.IGNORECASE)),
    ("Internship", re.compile(r"\b(intern|internship)\b", re.IGNORECASE)),
    ("Freelance", re.compile(r"\bfreelance\b", re.IGNORECASE)),
    ("Permanent", re.compile(r"\bpermanent\b", re.IGNORECASE)),
)

_WS_RE = re.compile(r"[ \t\u00a0]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def clean_text(text: str) -> str:
    """Collapse repeated whitespace while preserving line structure."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = _WS_RE.sub(" ", text)
    lines = [line.strip() for line in text.split("\n")]
    text = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", text).strip()


def html_to_text(html: str) -> str:
    """Convert an HTML body into plain text (line-structured)."""
    if not html:
        return ""
    # Block-level tags are translated to newlines so list items stay separate.
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "meta", "title"]):
        tag.decompose()
    for br in soup.find_all(["br", "hr"]):
        br.replace_with("\n")
    for block in soup.find_all(["p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table"]):
        block.append("\n")
    return clean_text(soup.get_text("\n"))


def extract_emails(text: str) -> list[str]:
    """Return all unique email addresses found in ``text`` (order preserved)."""
    if not text:
        return []
    seen: list[str] = []
    for match in _EMAIL_RE.findall(text):
        address = match.lower()
        if address not in seen:
            seen.append(address)
    return seen


def extract_application_email(text: str, fallback_text: str = "") -> str:
    """Return the most likely job application email address, or an empty string."""
    for source in (text, fallback_text):
        for address in extract_emails(source or ""):
            if not _NON_APPLICATION_PATTERN.search(address):
                return address
    return ""


def extract_salary(text: str) -> str:
    """Return the first salary-like amount found in ``text``."""
    if not text:
        return ""
    for pattern in _SALARY_PATTERNS:
        match = pattern.search(text)
        if match:
            return " ".join(match.group(0).split())
    return ""


_SALARY_HINT_RE = re.compile(
    r"[$\u20ac\u00a3\u20b9]\s?\d|\d[\d,]+\s?(?:a|per|/)\s?(?:year|yr|annum|hour|hr|month|mo)|"
    r"(?:salary|compensation)\b",
    re.IGNORECASE,
)


def looks_like_salary(text: str) -> bool:
    """Heuristically decide whether a single line is a salary/compensation line."""
    return bool(text) and bool(_SALARY_HINT_RE.search(text))


def extract_employment_type(text: str) -> str:
    """Return the first recognised employment type found in ``text``."""
    if not text:
        return ""
    for label, pattern in _EMPLOYMENT_TYPE_PATTERNS:
        if pattern.search(text):
            return label
    return ""
