"""Lightweight INI configuration loader (stdlib ``configparser``).

NOVA accepts configuration from two places, with environment variables taking
precedence over the INI file:

1. ``.env`` / environment variables (see ``.env.example``) - secrets live here.
2. ``config/nova.ini`` (copy of ``config/nova.example.ini``) - human-readable,
   non-secret defaults that are easy to tweak without touching code.

The INI file is **optional**: when it is missing, built-in defaults apply.
"""

from __future__ import annotations

import configparser
from pathlib import Path


def load_ini(path: Path) -> dict[str, dict[str, str]]:
    """Read an INI file into ``{section: {key: value}}``.

    Returns an empty mapping when the file does not exist or cannot be parsed -
    configuration must never crash the application.
    """
    if not path.exists():
        return {}

    parser = configparser.ConfigParser()
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, OSError):
        return {}

    return {section: dict(parser.items(section)) for section in parser.sections()}
