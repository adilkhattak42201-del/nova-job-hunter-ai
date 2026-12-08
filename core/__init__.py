"""Core package: domain models, parsers, validation and the collection pipeline."""

from core.confidence import compute_confidence, confidence_band
from core.models import PLATFORM_INDEED, PLATFORM_LINKEDIN, PLATFORM_UNKNOWN, ParsedJob, RawEmail
from core.status import ProcessingStatus

__all__ = [
    "ParsedJob",
    "RawEmail",
    "PLATFORM_LINKEDIN",
    "PLATFORM_INDEED",
    "PLATFORM_UNKNOWN",
    "ProcessingStatus",
    "compute_confidence",
    "confidence_band",
]
