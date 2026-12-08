"""Tests that logs never expose personal information (email addresses)."""

import logging

from config.logging_config import RedactingFormatter, redact


def test_redact_masks_local_part_but_keeps_domain():
    assert redact("contact adil@example.com now") == "contact a***@example.com now"
    assert "example.com" in redact("someone@example.com")


def test_redact_handles_multiple_addresses():
    result = redact("from a@x.com to bob@y.org")
    assert "a@x.com" not in result
    assert "bob@y.org" not in result
    assert "x.com" in result and "y.org" in result


def test_redact_leaves_plain_text_untouched():
    assert redact("no email here") == "no email here"
    assert redact("") == ""


def test_formatter_redacts_rendered_message():
    formatter = RedactingFormatter(fmt="%(message)s")
    record = logging.LogRecord(
        name="nova.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="sending alert to recruiter@company.com",
        args=None,
        exc_info=None,
    )
    rendered = formatter.format(record)
    assert "r***@company.com" in rendered
    assert "recruiter@company.com" not in rendered
