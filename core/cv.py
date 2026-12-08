"""CV loading for AI match scoring (Milestone 3).

The user's CV is read from a local file - either a **PDF** (via ``pypdf``) or a
plain-text file. The extracted text is the only thing sent to Gemini for
matching; the file itself is never uploaded or transmitted anywhere else.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from core.extractors import clean_text
from core.skills import extract_skills

# How much CV text is sent to the model (keeps requests small and cheap).
MAX_CV_CHARS = 12_000


class CvError(RuntimeError):
    """Raised when the CV file is missing or cannot be read."""


@dataclass
class CvProfile:
    """A loaded, text-extracted CV used as the matching reference."""

    text: str = ""
    source: str = ""
    skills: list[str] = field(default_factory=list)
    word_count: int = 0

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


def _extract_pdf_text(path: Path) -> str:
    """Extract text from every page of a PDF (best effort per page)."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise CvError(
            "The 'pypdf' package is required to read PDF CVs. "
            "Install it with 'pip install pypdf'."
        ) from exc

    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # noqa: BLE001 - surface a friendly error
        raise CvError(f"Could not open the PDF CV '{path}': {exc}") from exc

    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 - skip an unreadable page
            continue
    return "\n".join(pages)


def load_cv_text(path: str | Path) -> str:
    """Return the plain text of a CV file (``.pdf`` / ``.txt`` / ``.md``)."""
    cv_path = Path(path).expanduser()
    if not cv_path.exists():
        raise CvError(f"CV file not found at '{cv_path}'.")

    if cv_path.suffix.lower() == ".pdf":
        return _extract_pdf_text(cv_path)

    try:
        return cv_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise CvError(f"Could not read the CV file '{cv_path}': {exc}") from exc


def load_cv_profile(path: str | Path) -> CvProfile:
    """Load a CV file into a :class:`CvProfile` (hidden skills + word count)."""
    text = clean_text(load_cv_text(path))
    return CvProfile(
        text=text,
        source=str(path),
        skills=extract_skills(text),
        word_count=len(text.split()),
    )



@dataclass
class CvDetails:
    source: str = ""
    name: str = ""
    contact: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    education: list[str] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)
    summary: str = ""
    experience_level: str = "Student / Entry-level (based on CV)"


def extract_cv_profile_details(path: str | Path) -> CvDetails:
    """Extract a structured profile from the actual CV text (no invented facts)."""
    cv_path = Path(path).expanduser()
    text = clean_text(load_cv_text(cv_path))
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    details = CvDetails(source=str(cv_path))
    lower = text.lower()

    for line in lines[:12]:
        ll=line.lower().strip()
        if "muhammad" in ll and len(line.split()) <= 5 and "@" not in ll and "http" not in ll and ".com" not in ll:
            details.name = line.strip()
            break
    if not details.name:
        for line in lines[:12]:
            if line.isupper() and len(line.split()) <= 5 and "CONTACT" not in line and "SKILL" not in line:
                details.name = line.strip(); break

    for line in lines:
        ll = line.lower()
        if "@" in line or "+92" in line or ll.startswith("http") or "github.com" in ll or "linkedin.com" in ll or "fiverr.com" in ll:
            details.links.append(line.strip())
        if "karachi" in ll and "pakistan" in ll:
            if line.strip() not in details.contact:
                details.contact.append(line.strip())

    sections = {"CONTACT":[],"ONLINE":[],"SKILLS":[],"LANGUAGES":[],"EDUCATION":[],"PROJECTS":[],"EXPERIENCE":[],"PROFESSIONAL SUMMARY":[]}
    current = None
    for line in lines:
        key = line.strip().upper().rstrip(":")
        if key in sections:
            current = key
            continue
        if current:
            sections[current].append(line.strip())

    details.contact = list(dict.fromkeys(details.contact + sections["CONTACT"]))
    details.links = list(dict.fromkeys(details.links + sections["ONLINE"]))
    skill_lines = []
    capture = False
    for line in lines:
        u=line.upper()
        if u in {"SKILLS","AI & AUTOMATION","MACHINE LEARNING","COMPUTER VISION","DATA & TOOLS","APP DEVELOPMENT","DESIGN"}:
            capture=True
            if u!="SKILLS":
                skill_lines.append(line.strip())
            continue
        if capture and u in {"LANGUAGES","EDUCATION","PROJECTS","EXPERIENCE","PROFESSIONAL SUMMARY","KEY PROJECT"}:
            capture=False
        if capture and line.strip() and line.upper() not in {"SKILLS"}:
            skill_lines.append(line.strip())
    details.skills = list(dict.fromkeys([s for s in skill_lines if len(s) < 120]))
    details.languages = list(dict.fromkeys(sections["LANGUAGES"]))
    details.education = list(dict.fromkeys(sections["EDUCATION"]))
    details.projects = list(dict.fromkeys(sections["PROJECTS"] or sections["EXPERIENCE"]))
    if sections["PROFESSIONAL SUMMARY"]:
        details.summary = " ".join(sections["PROFESSIONAL SUMMARY"][:6])[:1200]
    else:
        details.summary = " ".join(lines[:8])[:1200]
    if "intern" in lower or "student" in lower or "trainee" in lower:
        details.experience_level = "Student / Entry-level / Internship-eligible (from CV)"
    return details

def resolve_active_cv_path(
    preferred: str | Path | None = None,
    *,
    session_factory=None,
) -> Path | None:
    """Return the CV file NOVA should use for matching / applications.

    Resolution order:

    1. ``preferred`` (the configured ``NOVA_CV_PATH``) when the file exists.
    2. The **active** CV uploaded through the dashboard (``cv_versions`` table).
    3. ``None`` when neither exists - callers must then skip scoring/sending.
    """
    if preferred:
        candidate = Path(preferred).expanduser()
        if candidate.exists():
            return candidate

    try:
        if session_factory is None:
            from config.settings import get_settings
            from database.models import Base
            from database.session import create_db_engine, make_session_factory

            settings = get_settings()
            engine = create_db_engine(settings.resolved_database_url)
            Base.metadata.create_all(engine)
            session_factory = make_session_factory(engine)

        from database.cv_repository import CvRepository

        active = CvRepository(session_factory).get_active()
        if active is not None:
            active_path = Path(active.filepath).expanduser()
            if active_path.exists():
                return active_path
    except Exception:  # noqa: BLE001 - a missing DB must not break scoring
        return None
    return None
