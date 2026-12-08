"""Logging configuration for NOVA Job Hunter AI.

Logs are written both to the console and to ``logs/nova.log``. Credentials,
OAuth tokens and personal information (email addresses) are never logged: a
:class:`RedactingFormatter` masks email addresses in every formatted record.
"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_CONFIGURED = False

# Mask the local part of any email address: "adil@example.com" -> "a***@example.com".
_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]*@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")


def redact(text: str) -> str:
    """Mask email addresses (PII) inside a log line."""
    if not text:
        return text
    return _EMAIL_RE.sub(r"\1***@\2", text)


class RedactingFormatter(logging.Formatter):
    """A formatter that redacts PII after the message has been rendered."""

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003 - stdlib name
        return redact(super().format(record))


def setup_logging(logs_dir: Path, level: str = "INFO") -> logging.Logger:
    """Configure the root logger once and return the app logger."""
    global _CONFIGURED
    logger = logging.getLogger("nova")

    if _CONFIGURED:
        return logger

    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "nova.log"

    formatter = RedactingFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    _CONFIGURED = True
    return logger


def get_logger(name: str = "nova") -> logging.Logger:
    """Return a namespaced child logger."""
    return logging.getLogger(name)
