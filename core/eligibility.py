"""Strict eligibility screening for foreign-only / restricted postings (v5).

Some otherwise well-matching jobs are legally impossible for a Pakistan-based
candidate: they demand US citizenship, a security clearance, work authorisation
in the US/EU/UK, or restrict remote work to a foreign country. Such jobs must
never be auto-applied to, so their match score is capped at
:data:`INELIGIBLE_SCORE_CAP` and the engine skips them.

The checks are deterministic and conservative: they only fire on explicit
phrases, so an ordinary Karachi / Pakistan or worldwide-remote job is never
penalised.
"""

from __future__ import annotations

import re

#: Score assigned to a job that is explicitly out of reach.
INELIGIBLE_SCORE_CAP = 20.0

#: Phrases that always block a candidate based in Pakistan.
_ALWAYS_BLOCKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "US citizenship required",
        (
            r"\bus[\s-]?citizens?(?:hip)?\b",
            r"\bu\.s\.\s*citizens?(?:hip)?\b",
            r"\bunited states citizen",
            r"\bgreen card\b",
            r"\bpermanent resident\b",
            r"\bcitizenship (?:is )?required\b",
            r"\bmust be (?:a )?(?:us|u\.s\.|united states) citizen",
        ),
    ),
    (
        "Security clearance required",
        (
            r"\bsecurity clearance\b",
            r"\bclearance required\b",
            r"\btop[\s-]?secret\b",
            r"\bts\s*/\s*sci\b",
            r"\bdod clearance\b",
            r"\bpublic trust clearance\b",
        ),
    ),
    (
        "Non-job digest/newsletter",
        (
            r"\b(?:tech|ai|job|jobs|community|weekly|daily|monthly)\s+(?:community\s+)?digest\b",
            r"\bnewsletter\b",
            r"\bweekly roundup\b",
            r"\bdaily roundup\b",
            r"\bjobs? radar\b",
            r"\bagents?-radar\b",
            r"\btop\s+\d+\s+(?:ai|tech|jobs?)\b",
        ),
    ),
    (
        "Non-job / GitHub issue / game mission / spam",
        (
            r"github\.com/.+/(?:issues|pull|discussions)/\d+",
            r"\bgithub issue\b",
            r"\bbug bounty\b",
            r"\bgame mission\b",
            r"\bside quest\b",
            r"\bturrets?\b",
            r"\bhostile turret\b",
            r"\battack_guard\b",
            r"\bevt_turret\b",
            r"\bcover me fires\b",
            r"\btutorial\b",
            r"\bcoding challenge\b.*\bjoin\b",
        ),
    ),
    (
        "US-only / foreign-restricted posting",
        (
            r"\bregion\s*:\s*usa\s*only\b",
            r"\bbased in the us\b",
            r"\bus[-\s]?based\b",
            r"\busa\s*only\b",
        ),
    ),
    (
        "Old/stale posting (>7 days)",
        (
            r"\bposted\s+1[0-9]\s+days?\s+ago\b",
            r"\bposted\s+[2-9][0-9]\s+days?\s+ago\b",
            r"\bposted\s+\d+\s+months?\s+ago\b",
            r"\bposted\s+a\s+month\s+ago\b",
            r"\b\d+\s+months?\s+ago\b",
        ),
    ),
)

#: Phrases that block only when the job is not explicitly worldwide-remote.
_AUTHORIZATION_BLOCKERS: tuple[str, ...] = (
    r"\bauthori[sz]ed to work in the (?:us|u\.s\.|united states|uk|united kingdom|eu|europe)\b",
    r"\bwork authori[sz]ation in the (?:us|u\.s\.|united states|uk|united kingdom|eu|europe)\b",
    r"\bright to work in the (?:uk|united kingdom|eu|europe)\b",
    r"\beligible to work in the (?:us|u\.s\.|united states|uk|united kingdom|eu|europe)\b",
    r"\bmust (?:be )?(?:based|located|reside) in (?:the )?(?:us|u\.s\.|united states|uk|united kingdom|canada|europe|eu|germany|australia|india|dubai|uae|saudi arabia)\b",
    r"\b(?:us|uk|eu|canada)[\s-]?based (?:only|candidates?)\b",
    r"\bonly (?:considering )?candidates? (?:based|located|residing) in (?:the )?(?:us|u\.s\.|united states|uk|united kingdom|canada|europe|eu)\b",
)

#: Remote restrictions such as "Remote (US only)".
_REMOTE_RESTRICTIONS: tuple[str, ...] = (
    r"\bremote\s*[\(\-–]\s*(?:us|u\.s\.|usa|united states|uk|united kingdom|canada|eu|europe)\s*(?:only)?\s*\)?",
    r"\bremote (?:in|within) (?:the )?(?:us|u\.s\.|usa|united states|uk|united kingdom|canada|eu|europe)\b",
    r"\b(?:us|uk|eu|canada)[\s-]?only remote\b",
    r"\bremote\s*[\(\-–]\s*(?:us|uk|eu|canada)\b",
)

#: Signals that a posting is genuinely open worldwide.
_WORLDWIDE_SIGNALS: tuple[str, ...] = (
    "worldwide",
    "work from anywhere",
    "anywhere in the world",
    "remote worldwide",
    "globally remote",
    "global remote",
    "remote-first worldwide",
    "international remote",
)

_WORLDWIDE_RE = re.compile("|".join(re.escape(s) for s in _WORLDWIDE_SIGNALS), re.IGNORECASE)
_ALWAYS_RE = tuple(
    (label, re.compile("|".join(patterns), re.IGNORECASE))
    for label, patterns in _ALWAYS_BLOCKERS
)
_AUTH_RE = re.compile("|".join(_AUTHORIZATION_BLOCKERS), re.IGNORECASE)
_REMOTE_RE = re.compile("|".join(_REMOTE_RESTRICTIONS), re.IGNORECASE)


def _haystack(
    *,
    title: str = "",
    description: str = "",
    skills: list[str] | tuple[str, ...] | None = None,
    location: str = "",
    company: str = "",
) -> str:
    return "\n".join(
        part
        for part in (
            title or "",
            company or "",
            description or "",
            ", ".join(str(skill) for skill in skills or []),
            location or "",
        )
        if part
    )


def eligibility_blockers(
    *,
    title: str = "",
    description: str = "",
    skills: list[str] | tuple[str, ...] | None = None,
    location: str = "",
    company: str = "",
) -> list[str]:
    """Return the reasons a job is out of reach (empty list = eligible)."""
    text = _haystack(title=title, description=description, skills=skills, location=location, company=company)
    if not text.strip():
        return []

    blockers: list[str] = []
    for label, pattern in _ALWAYS_RE:
        if pattern.search(text):
            blockers.append(label)

    # Explicit worldwide-remote wording lifts authorisation / region limits,
    # but never a citizenship or security-clearance requirement.
    worldwide = bool(_WORLDWIDE_RE.search(text))
    if not worldwide:
        if _AUTH_RE.search(text):
            blockers.append("US / EU / UK work authorization only")
        if _REMOTE_RE.search(text):
            blockers.append("Remote restricted to a foreign country")
    return blockers


def is_eligible(
    *,
    title: str = "",
    description: str = "",
    skills: list[str] | tuple[str, ...] | None = None,
    location: str = "",
    company: str = "",
) -> bool:
    """Return ``True`` when the job is open to a Pakistan-based candidate."""
    return not eligibility_blockers(
        title=title, description=description, skills=skills, location=location, company=company
    )


def cap_score_for_eligibility(
    score,
    blockers: list[str] | tuple[str, ...] | None = None,
) -> float | None:
    """Cap ``score`` at :data:`INELIGIBLE_SCORE_CAP` when ``blockers`` exist."""
    if score is None:
        return None
    try:
        value = float(score)
    except (TypeError, ValueError):
        return None
    if blockers:
        return min(value, INELIGIBLE_SCORE_CAP)
    return value


def eligibility_note(blockers: list[str] | tuple[str, ...] | None = None) -> str:
    """Return a short human explanation for an ineligible job."""
    if not blockers:
        return ""
    return (
        "Blocked by eligibility rule ("
        + "; ".join(blockers)
        + f"). Match score capped at {INELIGIBLE_SCORE_CAP:.0f}% and auto-apply skipped."
    )
