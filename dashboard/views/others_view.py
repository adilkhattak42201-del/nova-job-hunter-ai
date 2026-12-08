"""Jobs for Others page (v5).

Search jobs for someone else — Office Boy, Driver, Security Guard, Cleaner,
Cook, Helper, Delivery Rider and similar roles.

**No auto-apply ever happens here.** Jobs found on this page are stored with
``audience="other"`` and the auto-apply engine refuses to touch them. The page
only shows the job details plus a ready-to-forward WhatsApp message.
"""

from __future__ import annotations

from urllib.parse import quote

import streamlit as st

from config.settings import get_settings
from core.categories import OTHERS_CATEGORIES
from core.whatsapp_parser import build_share_text
from dashboard import components as ui
from dashboard.data import DashboardData
from discovery import DiscoveryQuery, DiscoveryService, build_default_providers


def _categories() -> list[str]:
    settings = get_settings()
    configured = [category for category in settings.others_categories if category.strip()]
    return configured or list(OTHERS_CATEGORIES)


def _run_search(
    data: DashboardData,
    *,
    category: str,
    location: str,
    remote: bool,
    providers: list[str],
    limit: int,
) -> object:
    """Search authorized sources for jobs for someone else (never auto-applied)."""
    service = DiscoveryService(
        data.jobs_repository,
        providers=build_default_providers(),
        matcher=None,  # CV matching is irrelevant for someone else's job
    )
    query = DiscoveryQuery(
        title=category,
        location=location,
        remote=remote,
        limit=limit,
        providers=tuple(providers),
        audience="other",
        strict_location=bool(get_settings().strict_location_filter),
    )
    return service.search(query)


def _render_search_form(data: DashboardData) -> None:
    settings = get_settings()
    available = list(build_default_providers().keys())
    categories = _categories()

    with st.form("nova_others_search"):
        row = st.columns([1.2, 1.4, 0.7, 0.7])
        with row[0]:
            category = st.selectbox("Role", options=categories, key="others_category")
        with row[1]:
            location = st.text_input(
                "Location",
                value=settings.discovery_location,
                key="others_location",
                help="Karachi / Pakistan by default. Remote jobs are also included.",
            )
        with row[2]:
            remote = st.toggle("Remote only", key="others_remote")
        with row[3]:
            limit = st.number_input(
                "Max per source", min_value=1, max_value=50, value=15, step=5,
                key="others_limit",
            )

        providers = st.multiselect(
            "Sources",
            options=available,
            default=available,
            key="others_providers",
            help="Authorized public job-board APIs and RSS feeds.",
        )
        submitted = st.form_submit_button("🔎 Search jobs for others", type="primary")

    if not submitted:
        return

    with st.spinner("Searching authorized sources…"):
        try:
            summary = _run_search(
                data,
                category=category,
                location=location,
                remote=bool(remote),
                providers=providers or available,
                limit=int(limit),
            )
            st.session_state["nova_others_summary"] = summary
        except Exception as exc:  # noqa: BLE001
            st.session_state["nova_others_summary"] = None
            st.error(f"Search failed: {exc}")


def _render_summary(summary) -> None:
    if summary is None:
        return
    ui.section("Search summary")
    cols = st.columns(4)
    cols[0].metric("Postings found", f"{summary.total_found:,}")
    cols[1].metric("Jobs saved", f"{summary.jobs_saved:,}")
    cols[2].metric("Duplicates skipped", f"{summary.duplicates_skipped:,}")
    cols[3].metric("Sources OK", f"{summary.providers_ok}/{summary.providers_total}")
    if summary.errors:
        with st.expander(f"Warnings ({len(summary.errors)})", expanded=False):
            for error in summary.errors:
                st.warning(error)


def _render_results(data: DashboardData) -> None:
    ui.section("Jobs for others")
    settings = get_settings()
    categories = _categories()

    row = st.columns([1.2, 1.2, 1])
    with row[0]:
        category = st.selectbox(
            "Filter by role", options=["All", *categories], key="others_filter_category"
        )
    with row[1]:
        search = st.text_input("Search title / company", key="others_filter_text")
    with row[2]:
        location_mode = st.toggle(
            "Karachi + Remote only",
            value=bool(settings.strict_location_filter),
            key="others_strict",
            help="Hide foreign on-site roles.",
        )

    frame = data.search_jobs_dataframe(
        text=search or None,
        category=None if category == "All" else category,
        audience="other",
        location_mode="pakistan_remote" if location_mode else None,
    )

    if frame.empty:
        st.info(
            "No jobs for others stored yet. Pick a role above and press "
            "**Search jobs for others**."
        )
        return

    st.caption(f"{len(frame):,} job(s) found for other people. These are never auto-applied.")
    display = frame.drop(
        columns=["Band", "Match Rationale", "Match Score", "Audience"], errors="ignore"
    )
    st.dataframe(
        display,
        use_container_width=True,
        hide_index=True,
        height=360,
        column_config={
            "URL": st.column_config.LinkColumn("Job URL", display_text="Open ↗"),
            "ID": st.column_config.NumberColumn("ID", width="small"),
        },
    )

    labels = {
        int(row["ID"]): (
            f"#{int(row['ID'])} · {row['Title'] or 'Untitled'} — "
            f"{row['Company'] or 'Unknown company'}"
        )
        for _, row in frame.iterrows()
    }
    selected = st.selectbox(
        "Inspect a job",
        options=list(labels.keys()),
        format_func=lambda job_id: labels[job_id],
        key="others_detail_select",
    )
    if selected is None:
        return

    job = frame[frame["ID"] == selected].iloc[0]
    left, right = st.columns([2, 1])
    with left:
        st.markdown(f"### {job['Title'] or 'Untitled role'}")
        st.markdown(
            f"**{job['Company'] or 'Unknown company'}** · "
            f"{job['Location'] or 'Location not stated'}"
        )
        if job["URL"]:
            st.markdown(f"[Open original posting ↗]({job['URL']})")
        st.markdown("**Details**")
        st.write(job["Skills"] or "—")
    with right:
        st.markdown(f"**Category**: {job['Category'] or '—'}")
        st.markdown(f"**Remote**: {'Yes' if job['Remote'] else 'No'}")
        st.markdown(f"**Employment**: {job['Employment Type'] or '—'}")
        st.markdown(f"**Salary**: {job['Salary'] or '—'}")
        st.markdown(f"**Apply email**: {job['Apply Email'] or '—'}")
        st.markdown(f"**Source**: {job['Source'] or '—'}")

    ui.section("Share on WhatsApp")
    share_text = build_share_text(job)
    st.code(share_text, language="text")
    st.link_button(
        "📤 Open WhatsApp with this message",
        "https://wa.me/?text=" + quote(share_text, safe=""),
    )
    st.caption(
        "Copy this message or share it directly. NOVA does not apply to jobs for "
        "other people — no CV is sent and no email is composed."
    )


def render(data: DashboardData) -> None:
    ui.hero(
        "Jobs for Others",
        "Find Office Boy, Driver, Security Guard and similar roles — share details, never auto-apply.",
        "OTHERS",
    )
    st.info(
        "**No auto-apply on this page.** Jobs found here are saved with "
        "`audience = other`, so NOVA will never email a CV for them. You get the "
        "job details and a WhatsApp-ready message to forward."
    )
    _render_search_form(data)
    _render_summary(st.session_state.get("nova_others_summary"))
    _render_results(data)
