"""NOVA Job Hunter AI - Streamlit dashboard package (Milestone 2).

The package is split into framework-agnostic building blocks
(:mod:`dashboard.data`, :mod:`dashboard.export`, :mod:`dashboard.metrics`,
:mod:`dashboard.theme`) and the Streamlit UI itself
(:mod:`dashboard.app`, :mod:`dashboard.views`, :mod:`dashboard.components`).

Keeping the data layer free of any Streamlit import means it can be unit
tested without a running web server, and it never fabricates statistics -
every number is read from the SQLite store produced by Milestone 1.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "2.0.0"
