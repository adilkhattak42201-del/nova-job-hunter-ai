"""Jobs page: professional table with search, filters, details and links."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard import job_cards
from dashboard.data import DashboardData
from dashboard.export import jobs_to_excel

# Column label used only for filtering; hidden from the on-screen table.
_HELPER_COLUMNS = ["Band", "Match Rationale"]


def _options(frame: pd.DataFrame, column: str) -> list[str]:
    """Return the sorted, non-empty unique values of a column."""
    if frame.empty or column not in frame.columns:
        return []
    return sorted({value for value in frame[column].dropna().unique().tolist() if value})


def _apply_filters(jobs: pd.DataFrame) -> pd.DataFrame:
    """Render the filter controls and return the filtered DataFrame."""
    with st.container():
        row1 = st.columns([2.2, 1, 1, 0.9])
        with row1[0]:
            query = st.text_input(
                "Search",
                placeholder="Search title, company, location, skills or category…",
                key="jobs_search",
            )
        with row1[1]:
            platforms = st.multiselect(
                "Platform", options=_options(jobs, "Platform"), key="jobs_platform"
            )
        with row1[2]:
            categories = st.multiselect(
                "Category", options=_options(jobs, "Category"), key="jobs_category"
            )
        with row1[3]:
            remote_only = st.toggle("Remote only", key="jobs_remote_only")

        row2 = st.columns([1.2, 1.2, 1.2, 1.0, 1.0])
        with row2[0]:
            bands = st.multiselect(
                "Confidence band",
                options=["high", "medium", "low", "unknown"],
                key="jobs_band",
            )
        with row2[1]:
            audiences = st.multiselect(
                "Audience",
                options=["self", "other"],
                default=["self", "other"],
                key="jobs_audience",
                help="'self' = your jobs; 'other' = jobs for someone else.",
            )
        with row2[2]:
            location = st.text_input(
                "Location contains", placeholder="e.g. Karachi", key="jobs_location"
            )
        with row2[3]:
            min_score = st.slider(
                "Min match score", min_value=0, max_value=100, value=0, step=5,
                key="jobs_min_score",
                help="Strict filter: only jobs with match_score >= this value are shown.",
            )
        with row2[4]:
            review_only = st.toggle("Needs review only", key="jobs_review_only")

        row3 = st.columns([1, 1, 2])
        with row3[0]:
            strict_location = st.toggle(
                "Karachi / Pakistan + Remote only",
                value=True,
                key="jobs_strict_location",
                help="Hide London, Berlin, San Francisco and other foreign on-site roles.",
            )
        with row3[1]:
            today_only = st.toggle(
                "Today's Date Only",
                value=bool(get_settings().today_only),
                key="jobs_today_only",
                help="Show only jobs discovered today (local system date).",
            )

    filtered = jobs.copy()
    if query:
        needle = query.strip().lower()
        columns = [c for c in ["Title", "Company", "Location", "Skills", "Category"] if c in filtered]
        haystack = filtered[columns].fillna("").agg(" ".join, axis=1).str.lower()
        filtered = filtered[haystack.str.contains(needle, regex=False)]
    if platforms:
        filtered = filtered[filtered["Platform"].isin(platforms)]
    if categories:
        filtered = filtered[filtered["Category"].isin(categories)]
    if remote_only:
        filtered = filtered[filtered["Remote"] == True]  # noqa: E712 - vectorised bool
    if bands:
        filtered = filtered[filtered["Band"].isin(bands)]
    if audiences and "Audience" in filtered:
        filtered = filtered[filtered["Audience"].isin(audiences)]
    if location:
        needle = location.strip().lower()
        filtered = filtered[filtered["Location"].fillna("").str.lower().str.contains(needle, regex=False)]
    if min_score > 0:
        filtered = filtered[filtered["Match Score"].notna() & (filtered["Match Score"] >= min_score)]
    if review_only:
        filtered = filtered[filtered["Issues"].notna() | (filtered["Confidence"] < 0.5)]
    if strict_location:
        locations = filtered["Location"].fillna("").str.lower()
        allowed = (
            filtered["Remote"].fillna(False).astype(bool)
            | locations.str.contains("karachi", regex=False)
            | locations.str.contains("pakistan", regex=False)
            | (locations.str.strip() == "")
        )
        filtered = filtered[allowed]
    if today_only:
        from core.time_utils import today_pk, to_pk_date

        today = today_pk()
        # Strict: only verified publication date counts as "today".
        pub = filtered["Email Date"] if "Email Date" in filtered.columns else pd.Series([None] * len(filtered))
        pub_dates = pub.apply(to_pk_date)
        filtered = filtered[pub_dates == today]

    return filtered


def _render_details(jobs: pd.DataFrame, data: DashboardData) -> int | None:
    """Show a detail panel for a single selected job; return its id."""
    if jobs.empty:
        return None

    ui.section("Job Details")
    labels = {
        row["ID"]: f"#{row['ID']} · {row['Title'] or 'Untitled'} — {row['Company'] or 'Unknown company'}"
        for _, row in jobs.iterrows()
    }
    selected = st.selectbox(
        "Select a job to inspect",
        options=list(labels.keys()),
        format_func=lambda job_id: labels[job_id],
        key="jobs_detail_select",
    )
    if selected is None:
        return None

    job = jobs[jobs["ID"] == selected].iloc[0]

    left, right = st.columns([2, 1])
    with left:
        st.markdown(f"### {job['Title'] or 'Untitled role'}")
        st.markdown(
            f"**{job['Company'] or 'Unknown company'}** · {job['Location'] or 'Location not stated'}"
        )
        ui.job_link_button(
            job["URL"],
            key=f"jobs_open_{selected}",
            title=str(job.get("Title") or ""),
            company=str(job.get("Company") or ""),
            description="",
        )
        st.markdown("**Required skills / requirements**")
        st.write(job["Skills"] or "—")
        if job["Match Rationale"]:
            st.markdown("**Match rationale**")
            st.write(job["Match Rationale"])

        with st.expander("🧠 Job briefing (English / Roman Urdu / Urdu)", expanded=False):
            job_obj = data.jobs_repository.get_job(int(selected))
            if job_obj is not None:
                job_cards.render_language_summary(
                    job_obj, key_prefix=f"jobs_brief_{selected}"
                )

        already_applied = int(selected) in data.applied_job_ids()
        if not job["Apply Email"] and not already_applied:
            if st.button(
                "✅ Mark as Applied",
                key=f"jobs_mark_{selected}",
                help="No email is sent; this records that you applied via the job link.",
            ):
                from dashboard.autopilot import build_auto_apply

                try:
                    build_auto_apply(data).mark_applied(int(selected))
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Could not mark the job as applied: {exc}")
                else:
                    st.success("Marked as applied. It is now in Application History.")
                    st.cache_data.clear()
                    st.rerun()
        elif already_applied:
            st.caption("✔ An application has already been recorded for this job.")
    with right:
        score = job["Match Score"]
        st.metric("CV match score", f"{score:.0f}/100" if pd.notna(score) else "—")
        st.metric("Parsing confidence", f"{job['Confidence']:.2f}" if pd.notna(job["Confidence"]) else "—")
        st.markdown(f"**Category**: {job['Category'] or '—'}")
        st.markdown(f"**Remote**: {'Yes' if job['Remote'] else 'No'}")
        st.markdown(f"**Platform**: {job['Platform']}")
        st.markdown(f"**Source**: {job['Source'] or '—'}")
        st.markdown(f"**Publication date (source)**: {job['Email Date'] or 'Date unverified'}")
        st.markdown(f"**Discovered at**: {job['Collected At'] or '—'}")
        st.markdown(f"**Employment**: {job['Employment Type'] or '—'}")
        st.markdown(f"**Salary**: {job['Salary'] or '—'}")
        st.markdown(f"**Apply email**: {job['Apply Email'] or '—'}")
        st.markdown(f"**Audience**: {job['Audience'] or 'self'}")
        st.markdown(f"**Needs review**: {'Yes' if job['Issues'] else 'No'}")

    with st.expander("Source email & validation details"):
        st.write(f"**Subject**: {job['Source Subject'] or '—'}")
        st.write(f"**Sender**: {job['Sender'] or '—'}")
        st.write(f"**Email date**: {job['Email Date'] or '—'}")
        st.write(f"**Collected at**: {job['Collected At'] or '—'}")
        st.write(f"**Validation issues**: {job['Issues'] or 'none'}")

    return int(selected)


def _render_cleanup(data: DashboardData, selected_id: int | None, jobs: pd.DataFrame) -> None:
    """Delete one job or clear stored jobs (with a confirmation step)."""
    ui.section("Clean up")
    if st.button("🗑️ Delete Low-Match & Junk Jobs (<70% / Stale)", key="jobs_cleanup_junk"):
        result = data.cleanup_low_match_and_stale(today_only=bool(get_settings().today_only))
        st.cache_data.clear()
        st.success(
            f"Deleted {result['jobs_deleted']} low-match/stale job(s), "
            f"{result['approvals_deleted']} approval(s), "
            f"{result['notifications_deleted']} old notification(s). "
            f"70%+ active matches and Application History were kept. (Today: {result['today']})"
        )
        st.rerun()
    left, right = st.columns(2)
    with left:
        if selected_id is not None:
            if ui.danger_zone(
                "Move selected job to Trash",
                f"Job #{selected_id} will be moved to recoverable Trash (pending approval removed). "
                "Application History is not affected.",
                button_label="🗑 Move selected job to Trash",
                key="jobs_delete_one",
            ):
                data.jobs_repository.move_to_trash([selected_id])
                data.approvals_repository.delete_for_jobs([selected_id])
                st.cache_data.clear()
                st.success(f"Job #{selected_id} moved to Trash.")
                st.rerun()
        else:
            st.caption("Select a job above to delete just that one.")
    with right:
        scope = st.selectbox(
            "Clear jobs",
            options=["All jobs", "My jobs (self)", "Jobs for others"],
            key="jobs_clear_scope",
        )
        audience = {
            "All jobs": None,
            "My jobs (self)": "self",
            "Jobs for others": "other",
        }[scope]
        scoped = (
            jobs
            if audience is None
            else jobs[(jobs["Audience"].fillna("self")) == audience]
        )
        if st.button("Move selected scope to Trash (recoverable)", key="jobs_move_trash", use_container_width=True):
            ids = [int(row["ID"]) for _, row in scoped.iterrows()]
            moved = data.jobs_repository.move_to_trash(ids)
            data.approvals_repository.delete_for_jobs(ids)
            st.cache_data.clear()
            st.success(f"Moved {moved:,} job(s) to Trash. Application History was not changed.")
            st.rerun()

    trash = data.jobs_repository.trash_jobs(limit=200)
    with st.expander(f"Trash ({len(trash)})", expanded=False):
        if not trash:
            st.caption("Trash is empty.")
        else:
            for job in trash[:50]:
                c1, c2, c3 = st.columns([4, 1, 1])
                c1.write(f"#{job.id} - {job.job_title or 'Untitled'} @ {job.company_name or 'Unknown'}")
                if c2.button("Restore", key=f"restore_job_{job.id}"):
                    data.jobs_repository.restore_from_trash([job.id])
                    st.cache_data.clear()
                    st.rerun()
                if c3.button("Delete forever", key=f"purge_job_{job.id}"):
                    data.jobs_repository.delete_jobs([job.id])
                    st.cache_data.clear()
                    st.rerun()
            confirmed = st.checkbox("Yes, permanently delete all trashed jobs", key="jobs_clear_trash_confirm")
            if st.button("Clear Trash permanently", key="jobs_clear_trash_button", disabled=not confirmed):
                purged = data.jobs_repository.clear_trash()
                st.cache_data.clear()
                st.success(f"Permanently deleted {purged:,} trashed job(s).")
                st.rerun()


def render(data: DashboardData) -> None:
    ui.hero("Jobs", "Every posting collected from your alerts and discovery sources.", "JOBS")

    jobs = data.jobs_dataframe()
    if jobs.empty:
        st.info("No jobs have been collected yet. Run a collection or a search to add jobs.")
        return

    filtered = _apply_filters(jobs)

    top = st.columns([1, 1, 1, 1, 1])
    with top[0]:
        st.metric("Matching jobs", f"{len(filtered):,}")
    with top[1]:
        st.metric("Total jobs", f"{len(jobs):,}")
    with top[2]:
        st.metric("Remote", f"{int(filtered['Remote'].sum()):,}")
    with top[3]:
        st.metric("Needing review", f"{(filtered['Issues'].notna()).sum():,}")
    with top[4]:
        from core.time_utils import to_pk_date
        if "Email Date" in filtered.columns:
            unverified = filtered["Email Date"].apply(lambda v: to_pk_date(v) is None)
            unverified_count = int(unverified.astype(bool).sum()) if len(unverified) else 0
        else:
            unverified_count = 0
        st.metric("Date unverified", f"{unverified_count:,}")

    st.write("")
    st.download_button(
        "⬇ Export filtered jobs (.xlsx)",
        data=jobs_to_excel(filtered.drop(columns=_HELPER_COLUMNS, errors="ignore")),
        file_name="nova_jobs.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    table = filtered.drop(columns=_HELPER_COLUMNS, errors="ignore")
    st.dataframe(
        table,
        use_container_width=True,
        hide_index=True,
        height=460,
        column_config={
            "URL": st.column_config.LinkColumn("Job URL", display_text="Open ↗"),
            "Confidence": st.column_config.NumberColumn("Confidence", format="%.2f"),
            "Match Score": st.column_config.NumberColumn("Match Score", format="%.0f"),
            "Remote": st.column_config.CheckboxColumn("Remote"),
            "ID": st.column_config.NumberColumn("ID", width="small"),
        },
    )

    selected_id = _render_details(filtered, data)
    _render_cleanup(data, selected_id, jobs)
