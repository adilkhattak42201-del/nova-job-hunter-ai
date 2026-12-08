"""Parser for LinkedIn job-alert emails."""

from __future__ import annotations

import re

from core.models import PLATFORM_LINKEDIN
from core.parsers.base import BaseJobParser


class LinkedInJobParser(BaseJobParser):
    """Extract jobs from LinkedIn "job alert" / "job picks" emails.

    LinkedIn links point to ``linkedin.com/jobs/view/<job-id>`` (sometimes via
    the ``/comm/`` tracking prefix); the numeric job id is the stable identity.
    """

    platform = PLATFORM_LINKEDIN
    job_url_re = re.compile(
        r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/(?:comm/)?jobs/view/\d+",
        re.IGNORECASE,
    )
