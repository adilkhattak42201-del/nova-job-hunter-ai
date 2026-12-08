"""Application History page: the audit trail of sent / failed applications."""

from __future__ import annotations

import streamlit as st

from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.export import dataframe_to_excel


def render(data: DashboardData) -> None:
    ui.hero(
        "Application History",
        "Every application NOVA has sent through the Gmail API, with status.",
        "APPLICATIONS",
    )

    applications = data.applications_dataframe()
    if applications.empty:
        st.info(
            "No applications have been sent yet. Use the **Apply** page to prepare "
            "and approve one."
        )
        return

    counts = applications["Status"].value_counts().to_dict()
    replied = (
        int((applications["Response"] == "replied").sum())
        if "Response" in applications
        else 0
    )
    cards = st.columns(5)
    with cards[0]:
        ui.metric_card("Total", f"{len(applications):,}", icon="✉")
    with cards[1]:
        ui.metric_card(
            "Sent (manual)",
            f"{counts.get('sent', 0) + counts.get('manual', 0):,}",
            icon="✓",
            variant="green",
        )
    with cards[2]:
        ui.metric_card(
            "Auto-sent",
            f"{counts.get('auto_sent', 0):,}",
            hint="80%+ matches",
            icon="⚡",
            variant="green",
        )
    with cards[3]:
        ui.metric_card("Replied", f"{replied:,}", icon="↩")
    with cards[4]:
        ui.metric_card("Failed", f"{counts.get('failed', 0):,}", icon="▲")

    if st.button("📬 Check Gmail responses", use_container_width=False):
        from core.applications import create_default_application_service

        with st.spinner("Checking Gmail threads for replies…"):
            try:
                service = create_default_application_service(data.applications_repository)
                found = service.check_responses(
                    notifier=lambda app, snippet: data.notifications_repository.add(
                        title="Employer replied",
                        description=f"{app.company_name or 'Company'} replied: {snippet}",
                        category="response",
                        related_item_id=app.id,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not check responses: {exc}")
            else:
                st.success(f"{found} new reply/replies found.")
                st.cache_data.clear()
                st.rerun()

    ui.section("Filter")
    controls = st.columns([1.2, 1.2, 2])
    with controls[0]:
        statuses = st.multiselect(
            "Status",
            options=sorted(applications["Status"].dropna().unique().tolist()),
            key="applications_status",
        )
    with controls[1]:
        submitted_only = st.toggle("Submitted only (real Gmail/web)", value=True, key="applications_submitted_only")
    with controls[2]:
        search = st.text_input("Search company / title / recipient", key="applications_search")

    filtered = applications.copy()
    if submitted_only and not statuses:
        filtered = filtered[filtered["Status"].isin(["sent", "auto_sent"])]
    if statuses:
        filtered = filtered[filtered["Status"].isin(statuses)]
    if search:
        needle = search.strip().lower()
        haystack = (
            filtered[["Company", "Job Title", "Recipient"]]
            .fillna("")
            .agg(" ".join, axis=1)
            .str.lower()
        )
        filtered = filtered[haystack.str.contains(needle, regex=False)]

    st.write("")
    st.download_button(
        "⬇ Export applications (.xlsx)",
        data=dataframe_to_excel(filtered, sheet_name="Applications"),
        file_name="nova_applications.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True,
        height=460,
        column_config={
            "Job URL": st.column_config.LinkColumn("Job URL", display_text="Open ↗"),
            "ID": st.column_config.NumberColumn("ID", width="small"),
        },
    )

    ui.section("Recent Failures")
    failures = applications[applications["Status"] == "failed"]
    if failures.empty:
        st.caption("No failed applications recorded.")
    else:
        for _, row in failures.head(20).iterrows():
            st.markdown(
                f"{ui.status_pill('failed')} **{row['Job Title'] or 'Untitled'}** "
                f"— {row['Company'] or 'Unknown company'} → `{row['Recipient']}`",
                unsafe_allow_html=True,
            )
            if row["Error"]:
                st.caption(row["Error"])

    ui.section("Clean up")
    if ui.danger_zone(
        "Clear application history",
        f"This deletes {len(applications):,} application record(s), every pending "
        "approval and the jobs waiting in the review queue. Emails already delivered "
        "to employers cannot be recalled.",
        button_label="🗑 Clear application history + pending",
        key="applications_clear",
    ):
        deleted = data.applications_repository.clear()
        approvals_deleted, jobs_deleted = data.clear_pending()
        st.cache_data.clear()
        st.success(
            f"Deleted {deleted:,} application record(s), {approvals_deleted:,} pending "
            f"approval(s) and {jobs_deleted:,} pending job(s)."
        )
        st.rerun()
