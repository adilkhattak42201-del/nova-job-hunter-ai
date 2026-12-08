"""Tests for the dashboard Excel export helpers."""

from __future__ import annotations

from io import BytesIO

import pandas as pd

from dashboard.export import dataframe_to_excel, history_to_excel, jobs_to_excel

# An .xlsx file is a ZIP archive - the magic bytes are "PK".
_ZIP_MAGIC = b"PK"


def test_dataframe_to_excel_returns_valid_workbook():
    frame = pd.DataFrame({"Title": ["Engineer"], "Confidence": [0.9]})
    payload = dataframe_to_excel(frame, sheet_name="Jobs")

    assert payload[:2] == _ZIP_MAGIC
    # The workbook must round-trip back into pandas.
    restored = pd.read_excel(BytesIO(payload), sheet_name="Jobs")
    assert list(restored.columns) == ["Title", "Confidence"]
    assert restored.iloc[0]["Title"] == "Engineer"


def test_jobs_export_uses_jobs_sheet():
    frame = pd.DataFrame({"Title": ["A", "B"], "Company": ["X", "Y"]})
    payload = jobs_to_excel(frame)
    restored = pd.read_excel(BytesIO(payload), sheet_name="Jobs")
    assert len(restored) == 2


def test_history_export_uses_history_sheet():
    frame = pd.DataFrame({"Message ID": ["m1"], "Status": ["success"]})
    payload = history_to_excel(frame)
    restored = pd.read_excel(BytesIO(payload), sheet_name="Email History")
    assert restored.iloc[0]["Status"] == "success"


def test_empty_export_still_produces_a_workbook():
    payload = jobs_to_excel(pd.DataFrame(columns=["Title", "Company"]))
    assert payload[:2] == _ZIP_MAGIC
