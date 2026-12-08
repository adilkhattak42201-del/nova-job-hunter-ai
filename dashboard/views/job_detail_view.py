from __future__ import annotations

import streamlit as st

from dashboard import components as ui
from dashboard.data import DashboardData
from core.score_bands import score_band


def _set_selected(job_id: int | None) -> None:
    st.session_state["selected_job_id"] = job_id


def render(data: DashboardData) -> None:
    ui.hero("Job Details", "Complete job information inside NOVA Hunter.", "JOB")
    job_id = st.session_state.get("selected_job_id")
    jobs = data.jobs_repository.all_jobs()
    if not jobs:
        st.info("No jobs available.")
        return

    options = {int(j.id): f"#{j.id} — {(j.job_title or 'Untitled')} @ {(j.company_name or 'Unknown')}" for j in jobs}
    ids = list(options.keys())
    if job_id not in options:
        job_id = ids[0]
        _set_selected(job_id)

    selected = st.selectbox("Select job", ids, format_func=lambda i: options.get(i, str(i)), index=ids.index(job_id) if job_id in ids else 0)
    _set_selected(int(selected))
    job = data.jobs_repository.get_job(int(selected))
    if job is None:
        st.error("Job not found.")
        return

    score = job.match_score
    band = score_band(score) if score is not None else "unscored"
    band_label = {"auto": "Ready for Approval (80%+)", "review": "Pending Review (70-79%)", "ignore": "Below 70% / Excluded"}.get(band, "Not scored")
    top = st.columns([2, 1, 1])
    with top[0]:
        st.markdown(f"## {job.job_title or 'Untitled role'}")
        st.markdown(f"**Company:** {job.company_name or 'Unknown'}")
        st.markdown(f"**Location:** {job.location or 'Not stated'}")
        st.markdown(f"**Source:** {job.source_platform or ''} / {job.discovery_source or ''}")
    with top[1]:
        st.metric("Match", f"{float(score):.0f}%" if isinstance(score, (int, float)) else "—")
    with top[2]:
        st.metric("Category", band_label)

    st.markdown(f"**Publication date:** {getattr(job, 'published_at', None) or job.email_date or 'Unknown / Unverified'}")
    st.markdown(f"**Discovered at:** {job.created_at}")
    st.markdown(f"**Application email:** {job.application_email or 'Not found'}")
    st.markdown(f"**Original job URL:** {job.job_url or 'Unavailable'}")
    ui.job_link_button(job.job_url or "", label="🔗 Open Original Job", key=f"detail_open_{job.id}", title=job.job_title or "", company=job.company_name or "", description=job.job_description or "", allow_search_fallback=False, prefer_chrome=True)

    ui.section("Match explanation")
    st.write(job.match_rationale or "No score rationale stored yet. Run Score & prepare/apply.")

    ui.section("Complete job description")
    st.write(job.job_description or "No description stored.")

    ui.section("Skills / metadata")
    st.write({"required_skills": job.skills_list, "salary": job.salary, "employment_type": job.employment_type, "remote": bool(job.is_remote), "audience": job.audience})

    ui.section("Actions")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        if st.button("Prepare/Approve (80%+)", key=f"detail_prepare_{job.id}", use_container_width=True):
            st.session_state["current_page"] = "Auto-Apply"
            st.rerun()
    with c2:
        if st.button("Skip / Move to Trash", key=f"detail_skip_{job.id}", use_container_width=True):
            data.jobs_repository.move_to_trash([int(job.id)])
            st.success("Moved to Trash (recoverable).")
            st.rerun()
    with c3:
        if st.button("Mark Reviewed", key=f"detail_reviewed_{job.id}", use_container_width=True):
            st.session_state[f"reviewed_{job.id}"] = True
            st.success("Marked reviewed in this session.")
    with c4:
        if st.button("Close Details", key=f"detail_close_{job.id}", use_container_width=True):
            st.session_state["current_page"] = "Overview"
            st.rerun()
