"""Export page: download collected jobs and email history as Excel workbooks."""

from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.export import history_to_excel, jobs_to_excel

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def render(data: DashboardData) -> None:
    ui.hero("Export", "Take your data with you as formatted Excel workbooks.", "EXPORT")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")

    jobs = data.jobs_dataframe()
    history = data.history_dataframe()

    ui.section("Jobs")
    cols = st.columns([1, 2])
    with cols[0]:
        ui.metric_card("Jobs available", f"{len(jobs):,}", icon="Σ")
    with cols[1]:
        st.write("")
        st.download_button(
            "⬇ Download jobs (.xlsx)",
            data=jobs_to_excel(jobs.drop(columns=["Band"])),
            file_name=f"nova_jobs_{stamp}.xlsx",
            mime=_XLSX_MIME,
            use_container_width=True,
            disabled=jobs.empty,
        )

    ui.section("Email History")
    cols = st.columns([1, 2])
    with cols[0]:
        ui.metric_card("Emails available", f"{len(history):,}", icon="✉")
    with cols[1]:
        st.write("")
        st.download_button(
            "⬇ Download email history (.xlsx)",
            data=history_to_excel(history),
            file_name=f"nova_email_history_{stamp}.xlsx",
            mime=_XLSX_MIME,
            use_container_width=True,
            disabled=history.empty,
        )

    st.caption("Exports reflect exactly what is stored in the database — missing fields stay empty.")
