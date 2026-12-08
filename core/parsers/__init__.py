"""Job-alert email parsers (LinkedIn, Indeed).

Each parser understands the structure of its platform's alert emails and turns
them into a list of :class:`core.models.ParsedJob` objects. Both HTML and
plain-text bodies are supported.
"""

from core.parsers.base import BaseJobParser, split_company_location
from core.parsers.indeed import IndeedJobParser
from core.parsers.linkedin import LinkedInJobParser

__all__ = [
    "BaseJobParser",
    "LinkedInJobParser",
    "IndeedJobParser",
    "split_company_location",
]
