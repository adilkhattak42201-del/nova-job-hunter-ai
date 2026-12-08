"""Generic parser for common job-alert portals (Rozee/Mustakbil/Bayt/Glassdoor).

It extracts job links matching known portal URL patterns. The base parser
handles container/text extraction.
"""

from __future__ import annotations

import re

from core.parsers.base import BaseJobParser


class RozeeJobParser(BaseJobParser):
    platform = "Rozee.pk"
    job_url_re = re.compile(
        r"https?://(?:www\.)?rozee\.pk/(?:job|jobs)/[^\s\"'<>]+",
        re.IGNORECASE,
    )


class MustakbilJobParser(BaseJobParser):
    platform = "Mustakbil"
    job_url_re = re.compile(
        r"https?://(?:www\.)?mustakbil\.com/(?:job|jobs|job-detail)/[^\s\"'<>]+",
        re.IGNORECASE,
    )


class BaytJobParser(BaseJobParser):
    platform = "Bayt.com"
    job_url_re = re.compile(
        r"https?://(?:www\.)?bayt\.com/[^\s\"'<>]*job[^\s\"'<>]*",
        re.IGNORECASE,
    )


class GlassdoorJobParser(BaseJobParser):
    platform = "Glassdoor"
    job_url_re = re.compile(
        r"https?://(?:www\.)?glassdoor\.[^\s\"'<>]*(?:job-listing|job|partner/jobListing)[^\s\"'<>]*",
        re.IGNORECASE,
    )
