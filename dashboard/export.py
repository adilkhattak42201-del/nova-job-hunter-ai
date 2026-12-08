"""Excel export helpers for the NOVA dashboard.

Exports are produced entirely from the labels/rows handed in by
:mod:`dashboard.data`, so what the user sees in the UI is exactly what lands in
the spreadsheet. Missing values stay empty - nothing is invented.
"""

from __future__ import annotations

from io import BytesIO
from typing import Iterable

import pandas as pd
from openpyxl.styles import Font

# A friendly default sheet name per export kind.
_SHEET_NAMES = {"jobs": "Jobs", "history": "Email History"}


def _autofit_columns(worksheet, max_width: int = 60) -> None:
    """Widen columns to their content (bounded) for readability."""
    for column_cells in worksheet.columns:
        longest = 0
        letter = column_cells[0].column_letter
        for cell in column_cells:
            value = "" if cell.value is None else str(cell.value)
            longest = max(longest, len(value))
        worksheet.column_dimensions[letter].width = min(longest + 2, max_width)


def dataframe_to_excel(
    dataframe: pd.DataFrame,
    *,
    sheet_name: str = "Sheet1",
    header: Iterable[str] | None = None,
) -> bytes:
    """Serialise ``dataframe`` to ``.xlsx`` bytes with light styling.

    Parameters
    ----------
    dataframe:
        The table to export (already labelled for the end user).
    sheet_name:
        Worksheet name.
    header:
        Optional explicit header labels; defaults to the DataFrame columns.
    """
    buffer = BytesIO()
    export_df = dataframe.copy()
    if header is not None:
        export_df.columns = list(header)

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        export_df.to_excel(writer, index=False, sheet_name=sheet_name)
        worksheet = writer.sheets[sheet_name]

        # Bold header row + freeze it so scrolling keeps labels visible.
        bold = Font(bold=True)
        for cell in worksheet[1]:
            cell.font = bold
        worksheet.freeze_panes = "A2"
        _autofit_columns(worksheet)

    return buffer.getvalue()


def jobs_to_excel(dataframe: pd.DataFrame) -> bytes:
    """Export a jobs DataFrame to ``.xlsx`` bytes."""
    return dataframe_to_excel(dataframe, sheet_name=_SHEET_NAMES["jobs"])


def history_to_excel(dataframe: pd.DataFrame) -> bytes:
    """Export a processing-history DataFrame to ``.xlsx`` bytes."""
    return dataframe_to_excel(dataframe, sheet_name=_SHEET_NAMES["history"])
