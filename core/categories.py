"""Job categorisation, remote detection and location matching (Milestone 3).

These helpers are deterministic and explainable: they classify a discovered job
into a coarse **category** by matching a curated keyword vocabulary against its
title / description / skills, and flag whether a posting is **remote**. Nothing
is invented - an unrecognised job simply falls into ``"Other"``.
"""

from __future__ import annotations

import re

# The coarse category taxonomy shown in the dashboard.
CATEGORY_OTHER = "Other"

# Ordered ``(category, keywords)`` - order defines tie-breaking priority.
_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Python Developer",
        ("python", "django", "flask", "fastapi", "odoo", "celery", "pytest", "poetry"),
    ),
    (
        "n8n Automation",
        ("n8n", "zapier", "make.com", "make.com", "workflow automation",
         "automation engineer", "api integration", "webhook", "airtable", "automation"),
    ),
    (
        "AI / ML Engineer",
        ("machine learning", "deep learning", "artificial intelligence", " ai ",
         "ml engineer", "nlp", "llm", "tensorflow", "pytorch", "computer vision",
         "generative", "prompt engineer", "data science", "scikit"),
    ),
    (
        "Data Analyst",
        ("data analyst", "data analysis", "business intelligence", "tableau",
         "power bi", "looker", "sql", "excel", "reporting", "dashboards", "analytics"),
    ),
    (
        "Virtual Assistant",
        ("virtual assistant", "executive assistant", "administrative assistant",
         "data entry", "personal assistant", "virtual admin", "calendar management",
         "appointment setting"),
    ),
    (
        "Web Developer",
        ("frontend", "front-end", "backend", "back-end", "full stack", "fullstack",
         "react", "vue", "angular", "next.js", "javascript", "typescript", "html",
         "css", "node.js", "web developer", "laravel", "php"),
    ),
    (
        "Mobile Developer",
        ("android", "ios developer", "flutter", "react native", "swift", "kotlin",
         "mobile developer", "mobile app"),
    ),
    (
        "DevOps / Cloud",
        ("devops", "sre", "site reliability", "kubernetes", "docker", "terraform",
         "aws", "azure", "gcp", "ci/cd", "cloud engineer", "platform engineer"),
    ),
    (
        "QA / Testing",
        ("quality assurance", "qa engineer", "qa analyst", "test engineer",
         "automation testing", "selenium", "manual testing", "sdet"),
    ),
    (
        "Digital Marketing",
        ("digital marketing", "seo", "sem", "social media", "content marketing",
         "google ads", "performance marketing", "marketing"),
    ),
    (
        "Sales / Business Development",
        ("sales", "business development", "account executive", "account manager",
         "lead generation", "inside sales", "bdm"),
    ),
    (
        "Customer Support",
        ("customer support", "customer service", "call center", "help desk",
         "helpdesk", "technical support", "customer care"),
    ),
    (
        "Content / Writing",
        ("content writer", "copywriter", "copywriting", "technical writer",
         "editor", "blog", "ghostwriter"),
    ),
    # --- v5: categories used by the "Jobs for Others" page ---
    (
        "Office Boy",
        ("office boy", "office assistant", "tea boy", "peon", "runner",
         "support staff", "office helper", "naib qasid"),
    ),
    (
        "Driver",
        ("driver", "delivery driver", "truck driver", "chauffeur", "rider",
         "motorcycle rider", "bike rider"),
    ),
    (
        "Security Guard",
        ("security guard", "guard", "watchman", "security officer", "security staff"),
    ),
    (
        "Cleaner",
        ("cleaner", "cleaning staff", "housekeeping", "janitor", "sweeper"),
    ),
    (
        "Cook",
        ("cook", "chef", "kitchen helper", "kitchen staff", "bawarchi"),
    ),
    (
        "Helper",
        ("helper", "labour", "labor", "loader", "packer", "warehouse helper"),
    ),
    (
        "Delivery Rider",
        ("delivery rider", "food rider", "courier", "delivery boy", "parcel delivery"),
    ),
)

ALL_CATEGORIES: tuple[str, ...] = tuple(category for category, _ in _CATEGORY_KEYWORDS) + (
    CATEGORY_OTHER,
)

#: Default categories offered on the "Jobs for Others" page.
OTHERS_CATEGORIES: tuple[str, ...] = (
    "Office Boy",
    "Driver",
    "Security Guard",
    "Cleaner",
    "Cook",
    "Helper",
    "Delivery Rider",
)

#: Locations that are clearly outside Pakistan (used by the strict filter).
FOREIGN_LOCATION_SIGNALS: tuple[str, ...] = (
    "london", "berlin", "amsterdam", "san francisco", "new york", "munich",
    "germany", "united states", "usa", "u.s.", "uk", "united kingdom",
    "canada", "australia", "dubai", "uae", "saudi", "qatar", "singapore",
    "india", "bangalore", "bengaluru", "mumbai", "delhi",
    "paris", "france", "spain", "netherlands", "sweden", "poland", "ireland",
)

#: Positive Pakistan location signals.
PAKISTAN_LOCATION_SIGNALS: tuple[str, ...] = (
    "karachi", "pakistan", "lahore", "islamabad", "rawalpindi", "faisalabad",
    "multan", "peshawar", "quetta", "sindh",
)

#: Signals that make a foreign posting acceptable (remote / worldwide).
WORLDWIDE_SIGNALS: tuple[str, ...] = (
    "worldwide", "anywhere", "global", "fully remote", "remote-first",
    "remote first", "work from anywhere", "distributed", "international",
)

# Signals that strongly imply a remote / distributed role.
_REMOTE_SIGNALS: tuple[str, ...] = (
    "remote", "work from home", "work-from-home", "wfh", "telecommute",
    "fully remote", "100% remote", "remote-first", "remote first",
    "anywhere in", "work anywhere", "distributed team", "home-based", "home based",
)
_REMOTE_RE = re.compile("|".join(re.escape(s) for s in _REMOTE_SIGNALS), re.IGNORECASE)


def detect_category(
    title: str = "",
    description: str = "",
    skills: list[str] | None = None,
) -> str:
    """Return the best-matching category for a job, or ``"Other"``.

    A keyword found in the **title** weighs double, so a "Python Developer"
    title wins over an incidental mention in the description.
    """
    title_text = (title or "").lower()
    body_text = f"{description or ''}\n{', '.join(skills or [])}".lower()
    if not title_text and not body_text:
        return CATEGORY_OTHER

    best_category = CATEGORY_OTHER
    best_score = 0
    for category, keywords in _CATEGORY_KEYWORDS:
        score = 0
        for keyword in keywords:
            if keyword in title_text:
                score += 2
            elif keyword in body_text:
                score += 1
        if score > best_score:
            best_score = score
            best_category = category
    return best_category


def is_remote_job(
    location: str = "",
    title: str = "",
    description: str = "",
    tags: list[str] | None = None,
) -> bool:
    """Return ``True`` when any text field signals a remote role."""
    haystack = "\n".join(
        [location or "", title or "", description or "", ", ".join(tags or [])]
    )
    if not haystack.strip():
        return False
    return bool(_REMOTE_RE.search(haystack))


def location_tokens(location: str) -> list[str]:
    """Split a location string into normalised, meaningful search tokens."""
    if not location:
        return []
    raw = re.split(r"[,/|]", location.lower())
    tokens = [token.strip() for token in raw if len(token.strip()) >= 3]
    return tokens


def matches_location(job_location: str, target_location: str) -> bool:
    """Return ``True`` when ``job_location`` matches the desired location.

    An empty ``target_location`` matches everything. Any significant token of
    the target (e.g. ``"karachi"`` or ``"pakistan"``) appearing in the job
    location is treated as a match so "Karachi, Pakistan" also matches
    "Karachi" or "Pakistan".
    """
    tokens = location_tokens(target_location)
    if not tokens:
        return True
    candidate = (job_location or "").lower()
    if not candidate:
        return False
    return any(token in candidate for token in tokens)


def _has_signal(text: str, signals: tuple[str, ...]) -> bool:
    lowered = (text or "").lower()
    return any(signal in lowered for signal in signals)


def is_foreign_location(location: str, description: str = "") -> bool:
    """Return ``True`` when the location clearly points outside Pakistan."""
    haystack = f"{location or ''}\n{description or ''}"
    if _has_signal(location or "", PAKISTAN_LOCATION_SIGNALS):
        return False
    return _has_signal(haystack, FOREIGN_LOCATION_SIGNALS)


def is_pakistan_location(location: str, description: str = "") -> bool:
    """Return ``True`` when the posting is located in Pakistan."""
    return _has_signal(f"{location or ''}\n{description or ''}", PAKISTAN_LOCATION_SIGNALS)


def is_worldwide_or_remote(
    location: str, description: str = "", title: str = "", remote: bool = False
) -> bool:
    """Return ``True`` for remote / worldwide-friendly postings."""
    if remote:
        return True
    haystack = f"{location or ''}\n{description or ''}\n{title or ''}"
    return _has_signal(haystack, WORLDWIDE_SIGNALS) or is_remote_job(
        location, title, description
    )


def is_karachi_location(location: str, description: str = "", title: str = "") -> bool:
    hay = f"{location} {description[:200]} {title}".lower()
    return "karachi" in hay


def is_allowed_location(
    location: str,
    *,
    is_remote: bool = False,
    description: str = "",
    title: str = "",
    strict: bool = True,
) -> bool:
    """Return ``True`` when a job passes the strict Karachi-only rule.

    With ``strict=False`` every location is allowed.
    With strict mode (default): only jobs explicitly mentioning Karachi are allowed.
    """
    if not strict:
        return True
    return is_karachi_location(location, description, title)
