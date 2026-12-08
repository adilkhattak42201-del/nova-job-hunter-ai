"""Apply page: prepare, review, edit and approve a job application.

Safety model (enforced by :mod:`core.applications`, mirrored in the UI):

* nothing is sent without an explicit *Approve & Send* click for that job;
* the recipient is only ever the job's stored application email - validated;
* when no application email exists the page shows **MANUAL APPLY REQUIRED**
  with a link to the original posting;
* the configured CV file is the only attachment, and sending is blocked if it
  is missing.
"""

from __future__ import annotations

from dataclasses import replace

import streamlit as st

from core.applications import (
    ApplicationError,
    create_default_application_service,
)
from dashboard import components as ui
from dashboard.data import DashboardData


def _clear_application_state() -> None:
    for key in ("apply_preview", "apply_editing"):
        st.session_state.pop(key, None)


def _render_job_header(preview) -> None:
    ui.section("Application preview")
    left, right = st.columns([2, 1])
    with left:
        st.markdown(f"### {preview.job_title or 'Untitled role'}")
        st.markdown(f"**{preview.company or 'Unknown company'}**")
        if preview.job_url:
            st.markdown(f"[Open original posting ↗]({preview.job_url})")
        else:
            st.caption("No job URL was provided in the source.")
    with right:
        if preview.recipient_valid:
            st.success(f"Recipient\n\n{preview.recipient_email}", icon="✉")
        else:
            st.error("No verified application email", icon="⚠")
        st.caption(f"Draft engine: {preview.engine}")


def _render_manual_apply(preview) -> None:
    st.error(
        "**MANUAL APPLY REQUIRED** — no application email address was found for this "
        "job. NOVA will not invent one or send anywhere automatically.",
        icon="🚫",
    )
    if preview.job_url:
        st.markdown(f"**Apply here:** [Open the job posting ↗]({preview.job_url})")
    else:
        st.info("No job link is available either — check the source email for how to apply.")
    with st.expander("Draft email & cover letter (copy for a manual application)"):
        st.text_input("Subject", value=preview.subject, disabled=True, key="manual_subject")
        st.text_area("Email message", value=preview.body, height=200, disabled=True, key="manual_body")
        st.text_area("Cover letter", value=preview.cover_letter, height=260, disabled=True, key="manual_cover")


def _render_preview_editor(preview, service) -> None:
    job_id = preview.job_id
    editing = st.session_state.get("apply_editing", False)

    _render_job_header(preview)

    subject_key = f"apply_subject_{job_id}"
    body_key = f"apply_body_{job_id}"
    cover_key = f"apply_cover_{job_id}"

    subject = st.text_input(
        "Subject", value=preview.subject, key=subject_key, disabled=not editing
    )
    st.caption("Email message")
    body = st.text_area(
        "Email message", value=preview.body, key=body_key, height=220,
        disabled=not editing, label_visibility="collapsed",
    )
    st.caption("Cover letter")
    cover = st.text_area(
        "Cover letter", value=preview.cover_letter, key=cover_key, height=280,
        disabled=not editing, label_visibility="collapsed",
    )

    attach_col, link_col = st.columns(2)
    with attach_col:
        st.markdown("**Attachment**")
        if preview.has_cv:
            st.markdown(f"📎 `{preview.cv_filename}`")
        else:
            st.warning(
                f"CV not found at `{preview.cv_path}` — sending is disabled until it exists.",
                icon="⚠",
            )
    with link_col:
        st.markdown("**Profile links**")
        st.markdown(f"GitHub: {preview.github_url or '—'}")
        st.markdown(f"LinkedIn: {preview.linkedin_url or '—'}")

    for warning in preview.warnings:
        st.caption(f"• {warning}")

    if preview.already_applied:
        st.info(
            "You have **already sent** an application for this job. "
            "Duplicates are blocked — view it on the Application History page.",
            icon="✅",
        )

    st.divider()
    edit_col, send_col, cancel_col = st.columns([1, 1.5, 1])

    with edit_col:
        if st.button("✎ EDIT" if not editing else "✓ DONE EDITING", use_container_width=True):
            st.session_state["apply_editing"] = not editing
            st.rerun()

    with cancel_col:
        if st.button("✖ CANCEL", use_container_width=True):
            _clear_application_state()
            st.rerun()

    with send_col:
        confirmed = st.checkbox(
            f"I approve sending this email to {preview.recipient_email or '—'}",
            key=f"apply_confirm_{job_id}",
        )
        send_disabled = (not preview.can_send) or preview.already_applied or not confirmed
        if st.button(
            "✅ APPROVE & SEND",
            type="primary",
            use_container_width=True,
            disabled=send_disabled,
        ):
            edited = replace(preview, subject=subject, body=body, cover_letter=cover)
            try:
                record = service.send(edited, approved=True)
            except ApplicationError as exc:
                st.error(str(exc))
            else:
                st.success(
                    f"Application sent to **{record.recipient_email}**. "
                    f"Gmail message id: `{record.gmail_message_id}`."
                )
                _clear_application_state()
                st.cache_data.clear()


def render(data: DashboardData) -> None:
    ui.hero(
        "Apply",
        "Prepare, review and approve a job application. Nothing is sent without your approval.",
        "APPLY",
    )

    jobs = data.jobs_dataframe()
    if jobs.empty:
        st.info("No jobs available yet. Run a collection or a search first.")
        return

    applied = data.applied_job_ids()
    service = create_default_application_service(data.applications_repository)

    labels = {
        int(row["ID"]): (
            f"#{int(row['ID'])} · {row['Title'] or 'Untitled'} — "
            f"{row['Company'] or 'Unknown company'}"
            + ("  ✔ applied" if int(row["ID"]) in applied else "")
        )
        for _, row in jobs.iterrows()
    }
    selected = st.selectbox(
        "Select a job to apply to",
        options=list(labels.keys()),
        format_func=lambda job_id: labels[job_id],
        key="apply_select",
    )

    preview = st.session_state.get("apply_preview")
    if preview is not None and preview.job_id != selected:
        preview = None

    action_col, _ = st.columns([1, 3])
    with action_col:
        if st.button(
            "✎ Prepare application" if preview is None else "↻ Re-generate",
            type="primary",
            use_container_width=True,
        ):
            job = data.jobs_repository.get_job(int(selected))
            if job is None:
                st.error("That job could not be found in the database.")
                return
            for key in (f"apply_subject_{selected}", f"apply_body_{selected}", f"apply_cover_{selected}"):
                st.session_state.pop(key, None)
            with st.spinner("Preparing your application with Gemini…"):
                preview = service.build_preview(job)
            st.session_state["apply_preview"] = preview

    if preview is None:
        st.info("Select a job and click **Prepare application** to build a preview.")
        return

    if preview.manual_apply_required:
        _render_manual_apply(preview)
        return

    _render_preview_editor(preview, service)
