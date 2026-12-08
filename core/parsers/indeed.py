"""Parser for Indeed job-alert emails."""

from __future__ import annotations

import re

from core.models import PLATFORM_INDEED
from core.parsers.base import BaseJobParser


class IndeedJobParser(BaseJobParser):
    """Extract jobs from Indeed "job alert" emails.

    Indeed links carry the job key in the ``jk`` query parameter, which is the
    stable identity used for de-duplication.
    """

    platform = PLATFORM_INDEED
    job_url_re = re.compile(
        r"https?://(?:[a-z]{2,3}\.)?indeed\.[a-z.]+/"
        r"(?:viewjob|rc/clk|m/viewjob|pagead/clk|jobs/view)[^\s\"'<>]*",
        re.IGNORECASE,
    )
