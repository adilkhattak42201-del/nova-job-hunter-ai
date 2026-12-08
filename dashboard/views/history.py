"""Email History page: per-email processing audit trail."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.export import history_to_excel


def render(data: DashboardData) -> None:
    ui.hero("Email History", "The incremental-sync audit trail of processed emails.", "HISTORY")

    history = data.history_dataframe()
    if history.empty:
        st.info("No emails have been processed yet.")
        return

    counts = history["Status"].value_counts().to_dict()
    cards = st.columns(4)
    with cards[0]:
        ui.metric_card("Total Emails", f"{len(history):,}", icon="✉")
    with cards[1]:
        ui.metric_card("Success", f"{counts.get('success', 0):,}", icon="✓", variant="green")
    with cards[2]:
        ui.metric_card("Needs Review", f"{counts.get('needs_review', 0):,}", icon="◆", variant="amber")
    with cards[3]:
        ui.metric_card("Failed", f"{counts.get('failed', 0):,}", icon="▲")

    ui.section("Filter")
    controls = st.columns([1.4, 1, 2])
    with controls[0]:
        statuses = st.multiselect(
            "Status",
            options=sorted(history["Status"].dropna().unique().tolist()),
            key="history_status",
        )
    with controls[1]:
        min_jobs = st.number_input("Min jobs", min_value=0, value=0, step=1, key="history_min_jobs")
    with controls[2]:
        search = st.text_input("Search subject / sender / message id", key="history_search")

    filtered = history.copy()
    if statuses:
        filtered = filtered[filtered["Status"].isin(statuses)]
    if min_jobs:
        filtered = filtered[filtered["Jobs"] >= min_jobs]
    if search:
        needle = search.strip().lower()
        haystack = (
            filtered[["Subject", "Sender", "Message ID"]].fillna("").agg(" ".join, axis=1).str.lower()
        )
        filtered = filtered[haystack.str.contains(needle, regex=False)]

    st.write("")
    st.download_button(
        "⬇ Export history (.xlsx)",
        data=history_to_excel(filtered),
        file_name="nova_email_history.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True,
        height=520,
        column_config={"ID": st.column_config.NumberColumn("ID", width="small")},
    )

    ui.section("Recent Failures")
    failures = history[history["Status"] == "failed"]
    if failures.empty:
        st.caption("No failed emails recorded.")
    else:
        for _, row in failures.head(20).iterrows():
            st.markdown(
                f"{ui.status_pill('failed')} **{row['Subject'] or 'Untitled'}** "
                f"— `{row['Message ID']}`",
                unsafe_allow_html=True,
            )
            if row["Error"]:
                st.caption(row["Error"])

    ui.section("Clean up")
    if ui.danger_zone(
        "Clear email history",
        f"This deletes {len(history):,} processed-email row(s), every pending "
        "approval and the jobs waiting in the review queue. Gmail sync markers "
        "are kept, so the next run will not re-download your whole mailbox. "
        "Sent applications are kept in Application History.",
        button_label="🗑 Clear email history + pending",
        key="history_clear",
    ):
        deleted = data.history_repository.clear()
        approvals_deleted, jobs_deleted = data.clear_pending()
        st.cache_data.clear()
        st.success(
            f"Deleted {deleted:,} email history row(s), {approvals_deleted:,} pending "
            f"approval(s) and {jobs_deleted:,} pending job(s)."
        )
        st.rerun()
