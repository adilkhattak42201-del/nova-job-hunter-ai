"""Processing-status vocabulary shared by the sync history and the pipeline.

Every email that NOVA touches is recorded with exactly one of these statuses:

* ``SUCCESS``       - the email was parsed and at least one job was stored.
* ``FAILED``        - a permanent error occurred while fetching/parsing.
* ``NEEDS_REVIEW``  - the email was processed but produced no jobs, or its jobs
                      scored below the configured confidence threshold.
"""

from __future__ import annotations


class ProcessingStatus:
    """String constants for the ``processed_emails.status`` column."""

    SUCCESS = "success"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"

    ALL: tuple[str, ...] = (SUCCESS, FAILED, NEEDS_REVIEW)

    @classmethod
    def is_valid(cls, value: str) -> bool:
        """Return ``True`` if ``value`` is a recognised status."""
        return value in cls.ALL


class ApplicationStatus:
    """String constants for the ``applications.status`` column (Milestone 4).

    * ``SENT``      - the application email was accepted by the Gmail API.
    * ``AUTO_SENT`` - sent automatically because the CV match reached the
                      configured threshold (80% by default).
    * ``MANUAL``    - the user applied manually and marked the job as applied.
    * ``FAILED``    - the send attempt was made but failed (error stored).
    """

    SENT = "sent"
    AUTO_SENT = "auto_sent"
    MANUAL = "manual"
    FAILED = "failed"

    #: Statuses that mean "an application really went out".
    SENT_VALUES: tuple[str, ...] = (SENT, AUTO_SENT, MANUAL)

    ALL: tuple[str, ...] = (SENT, AUTO_SENT, MANUAL, FAILED)

    @classmethod
    def is_valid(cls, value: str) -> bool:
        """Return ``True`` if ``value`` is a recognised application status."""
        return value in cls.ALL

    @classmethod
    def is_sent(cls, value: str) -> bool:
        """Return ``True`` when ``value`` represents a delivered application."""
        return value in cls.SENT_VALUES
