"""Job Search page (Milestone 3): discover jobs from authorized sources.

Search a title / category against **authorized** public job-board APIs and RSS
feeds (plus optionally your Gmail job alerts), score every match against your CV
with Gemini, persist the results (de-duplicated) and explore them here.

No scraping of LinkedIn / Indeed and no automated applications happen here.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.export import jobs_to_excel
from discovery import DiscoveryQuery, build_default_providers, create_default_discovery_service

# The example job titles the user mentioned as a quick-start.
_EXAMPLE_TITLES = [
    "Python Developer",
    "AI Developer",
    "Data Analyst",
    "n8n Automation",
    "Virtual Assistant",
]

_RESULT_HELPER_COLUMNS = ["Band", "Match Rationale"]


def _gmail_runner(data: DashboardData):
    """Return a callable that runs one Gmail alert collection cycle."""

    def _run():
        from core.pipeline import JobCollectionPipeline
        from integrations.gmail_client import create_default_gmail_client

        pipeline = JobCollectionPipeline(
            create_default_gmail_client(),
            data.jobs_repository,
            data.history_repository,
        )
        return pipeline.run()

    return _run


def _run_search(
    data: DashboardData,
    *,
    title: str,
    location: str,
    remote: bool,
    providers: list[str],
    limit: int,
    include_gmail: bool,
    strict_location: bool = True,
):
    """Run one discovery search and return its summary."""
    gmail_runner = _gmail_runner(data) if include_gmail else None
    service = create_default_discovery_service(
        data.jobs_repository, gmail_runner=gmail_runner
    )
    query = DiscoveryQuery(
        title=title,
        location=location,
        remote=remote,
        limit=limit,
        providers=tuple(providers),
        audience="self",
        strict_location=strict_location,
    )
    return service.search(query, include_gmail=include_gmail)


def _render_search_form(settings, data: DashboardData) -> None:
    """Render the search controls and run a search on submit."""
    available = list(build_default_providers().keys())

    with st.form("nova_search"):
        st.text_input(
            "Job title or category",
            key="search_title",
            placeholder="e.g. " + ", ".join(_EXAMPLE_TITLES),
        )
        st.caption("Quick start: " + " · ".join(_EXAMPLE_TITLES))

        row = st.columns([1.4, 0.8, 0.8])
        with row[0]:
            st.text_input(
                "Location",
                value=settings.discovery_location,
                key="search_location",
                help="Default: Karachi, Pakistan. Use Remote below for remote-only jobs.",
            )
        with row[1]:
            st.toggle("Remote only", value=False, key="search_remote")
        with row[2]:
            st.number_input(
                "Max per provider", min_value=1, max_value=100, value=25, step=5,
                key="search_limit",
            )

        st.multiselect(
            "Sources", options=available, default=available, key="search_providers",
            help="Authorized public job-board APIs and RSS feeds.",
        )
        filters = st.columns(2)
        with filters[0]:
            strict = st.toggle(
                "Karachi only",
                value=True,
                key="search_strict",
                help="Hide London / Berlin / San Francisco and other foreign on-site roles.",
            )
        with filters[1]:
            st.toggle(
                "Also include Gmail job alerts",
                key="search_gmail",
                help="Runs the existing Gmail pipeline as an additional source.",
            )
        submitted = st.form_submit_button("🔎 Search jobs", type="primary")

    if not submitted:
        return

    with st.spinner("Searching authorized sources and scoring matches against your CV…"):
        try:
            summary = _run_search(
                data,
                title=st.session_state.get("search_title", ""),
                location=st.session_state.get("search_location", settings.discovery_location),
                remote=bool(st.session_state.get("search_remote", False)),
                providers=st.session_state.get("search_providers", available),
                limit=int(st.session_state.get("search_limit", 25)),
                include_gmail=bool(st.session_state.get("search_gmail", False)),
                strict_location=bool(
                    st.session_state.get("search_strict", settings.strict_location_filter)
                ),
            )
            st.session_state["nova_search_summary"] = summary
        except Exception as exc:  # noqa: BLE001 - surface any failure to the user
            st.session_state["nova_search_summary"] = None
            st.error(f"Search failed: {exc}")


def _render_summary(summary) -> None:
    """Render the headline metrics and per-source breakdown of a search."""
    ui.section("Search Summary")
    metrics = st.columns(5)
    metrics[0].metric("Postings found", f"{summary.total_found:,}")
    metrics[1].metric("Jobs saved", f"{summary.jobs_saved:,}")
    metrics[2].metric("Duplicates skipped", f"{summary.duplicates_skipped:,}")
    metrics[3].metric("Scored", f"{summary.jobs_scored:,}")
    metrics[4].metric("Sources OK", f"{summary.providers_ok}/{summary.providers_total}")

    engine_labels = {
        "gemini": "Gemini AI",
        "heuristic": "Offline heuristic (no Gemini key)",
        "unavailable": "Not scored (no CV loaded)",
    }
    st.caption(
        f"Match engine: **{engine_labels.get(summary.matching_engine, summary.matching_engine)}** "
        f"· {summary.duration_seconds}s"
    )

    if summary.provider_results:
        rows = [
            {
                "Source": result.provider,
                "Postings": len(result.postings),
                "Status": "ok" if result.ok else f"error: {result.error}",
            }
            for result in summary.provider_results
        ]
        with st.expander("Per-source breakdown", expanded=False):
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    if summary.errors:
        with st.expander(f"Warnings ({len(summary.errors)})", expanded=False):
            for error in summary.errors:
                st.warning(error)


def _render_results(data: DashboardData) -> None:
    """Render the stored jobs matching the last search, with result filters."""
    ui.section("Results")
    title = st.session_state.get("search_title", "")
    remote = bool(st.session_state.get("search_remote", False))

    row = st.columns([1.4, 1, 1.3, 0.9, 1.0])
    with row[0]:
        category = st.selectbox(
            "Category", options=["All", *data.distinct_categories()], key="search_res_category"
        )
    with row[1]:
        min_score = st.slider(
            "Min match score", min_value=0, max_value=100, value=0, step=5,
            key="search_res_min_score",
        )
    with row[2]:
        location_filter = st.text_input(
            "Location contains", key="search_res_location",
            placeholder="e.g. Karachi, Pakistan",
        )
    with row[3]:
        remote_only = st.toggle("Remote only", value=False, key="search_res_remote")
    with row[4]:
        strict_results = st.toggle(
            "Karachi only", value=True, key="search_res_strict"
        )

    frame = data.search_jobs_dataframe(
        text=title or None,
        category=None if category == "All" else category,
        location=location_filter or None,
        remote_only=remote_only,
        min_match_score=min_score if min_score > 0 else None,
        audience="self",
        location_mode="pakistan_remote" if strict_results else None,
    )

    if frame.empty:
        st.info(
            "No stored jobs match those filters yet. Try a broader title, or clear the filters."
        )
        return

    st.caption(f"{len(frame):,} matching job(s).")
    st.download_button(
        "⬇ Export results (.xlsx)",
        data=jobs_to_excel(frame.drop(columns=_RESULT_HELPER_COLUMNS, errors="ignore")),
        file_name="nova_search_results.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    table = frame.drop(columns=_RESULT_HELPER_COLUMNS, errors="ignore")
    st.dataframe(
        table,
        use_container_width=True,
        hide_index=True,
        height=440,
        column_config={
            "URL": st.column_config.LinkColumn("Job URL", display_text="Open ↗"),
            "Match Score": st.column_config.NumberColumn("Match Score", format="%.0f"),
            "Confidence": st.column_config.NumberColumn("Confidence", format="%.2f"),
            "Remote": st.column_config.CheckboxColumn("Remote"),
            "ID": st.column_config.NumberColumn("ID", width="small"),
        },
    )

    labels = {
        r["ID"]: f"#{r['ID']} · {r['Title'] or 'Untitled'} — {r['Company'] or 'Unknown company'}"
        for _, r in frame.iterrows()
    }
    selected = st.selectbox(
        "Inspect a job",
        options=list(labels.keys()),
        format_func=lambda job_id: labels[job_id],
        key="search_res_detail",
    )
    if selected is None:
        return
    job = frame[frame["ID"] == selected].iloc[0]

    left, right = st.columns([2, 1])
    with left:
        st.markdown(f"### {job['Title'] or 'Untitled role'}")
        st.markdown(f"**{job['Company'] or 'Unknown company'}** · {job['Location'] or 'Location not stated'}")
        if job["URL"]:
            st.markdown(f"[Open original posting ↗]({job['URL']})")
        st.markdown("**Requirements / skills**")
        st.write(job["Skills"] or "—")
        if job["Match Rationale"]:
            st.markdown("**Why this match**")
            st.write(job["Match Rationale"])
    with right:
        score = job["Match Score"]
        st.metric("CV match score", f"{score:.0f}/100" if pd.notna(score) else "—")
        st.markdown(f"**Category**: {job['Category'] or '—'}")
        st.markdown(f"**Remote**: {'Yes' if job['Remote'] else 'No'}")
        st.markdown(f"**Source**: {job['Source'] or '—'}")
        st.markdown(f"**Salary**: {job['Salary'] or '—'}")
        st.markdown(f"**Apply email**: {job['Apply Email'] or '—'}")


def render(data: DashboardData) -> None:
    ui.hero(
        "Job Search",
        "Discover jobs from authorized APIs and RSS feeds, scored against your CV.",
        "SEARCH",
    )
    settings = get_settings()

    _render_search_form(settings, data)

    summary = st.session_state.get("nova_search_summary")
    if summary is None:
        st.info(
            "Enter a job title or category and press **Search jobs**. Results are stored "
            "(de-duplicated) in your database and can be browsed on the **Jobs** page too."
        )
        return

    _render_summary(summary)
    _render_results(data)
