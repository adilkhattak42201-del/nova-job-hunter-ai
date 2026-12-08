"""Auto-Apply page: the 80% rule, the 70-79% review band and manual links."""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard import job_cards
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService


def _render_rules() -> None:
    settings = get_settings()
    ui.section("Your auto-apply rules")
    cols = st.columns(4)
    with cols[0]:
        ui.metric_card(
            "Auto-apply",
            "ON" if settings.auto_apply_enabled else "OFF",
            hint="Master switch",
            icon="⚡",
            variant="green" if settings.auto_apply_enabled else "",
        )
    with cols[1]:
        ui.metric_card(
            "Auto band",
            f"{settings.auto_apply_threshold:.0f}%+",
            hint="Applied automatically with your CV",
            icon="◎",
            variant="green",
        )
    with cols[2]:
        ui.metric_card(
            "Review band",
            "70–79%",
            hint="Read the briefing, then Confirm / Cancel",
            icon="👁",
            variant="amber",
        )
    with cols[3]:
        ui.metric_card(
            "Location rule",
            "Karachi + Remote" if settings.strict_location_filter else "All locations",
            hint="Foreign-only / restricted jobs are skipped",
            icon="📍",
        )
    st.info(
        f"**How it works:** jobs scoring **{settings.auto_apply_threshold:.0f}% or more** "
        "are applied to automatically with your CV attached. Jobs scoring **70–79%** wait "
        "here with a multilingual briefing and **Confirm & Apply** / **Cancel**. Anything "
        "below **70%** is ignored completely, and jobs that require US citizenship, a "
        "security clearance or foreign-only work authorization are capped at 20%."
    )


def _summary_for(data: DashboardData, job_id: int, key_prefix: str) -> None:
    job = data.jobs_repository.get_job(int(job_id))
    if job is None:
        return
    with st.expander("🧠 Job briefing (English / Roman Urdu / Urdu)", expanded=False):
        job_cards.render_language_summary(job, key_prefix=key_prefix)




def _render_ready(data: DashboardData) -> None:
    ui.section("Ready for Approval (80-100%)")
    ready = data.ready_jobs(limit=30)
    if not ready:
        st.info("No 80-100% jobs waiting for approval right now.")
        return
    st.caption("Prepared applications. Review details, then explicitly approve to send/submit. No automatic sending.")
    for item in ready:
        job_id = int(item["job_id"])
        score = item.get("match_score")
        score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "N/A"
        reason = item.get("reason") or "ready_80_email"
        with st.container():
            st.markdown(
                f"#### {item.get('title') or 'Untitled role'} "
                f"<span class='nova-pill nova-pill--success'>Ready {score_text}</span>",
                unsafe_allow_html=True,
            )
            st.markdown(
                f"**{item.get('company') or 'Unknown company'}** — {item.get('location') or 'Location not stated'} — match **{score_text}**"
            )
            if item.get("note"):
                st.caption(item["note"])
            if item.get("email"):
                st.caption(f"Application email: {item['email']}")
            ui.job_link_button(
                item.get("url") or "",
                label="🔗 Open Job Link",
                key=f"aa_ready_link_{job_id}",
                title=item.get("title") or "",
                company=item.get("company") or "",
                description=item.get("description") or "",
                allow_search_fallback=False,
                prefer_chrome=True,
            )

            # Prepared preview (email/form)
            job = data.jobs_repository.get_job(job_id)
            if job is not None and reason == "ready_80_email":
                with st.expander("Prepared Gmail application (review before approval)", expanded=False):
                    try:
                        from dashboard.autopilot import build_auto_apply
                        preview = build_auto_apply(data)._get_service().build_preview(job)
                        st.markdown(f"**To:** {preview.to}")
                        st.markdown(f"**Subject:** {preview.subject}")
                        st.text_area("Email body", preview.body, height=180, key=f"aa_ready_body_{job_id}")
                        st.text_area("Cover letter", preview.cover_letter, height=180, key=f"aa_ready_cover_{job_id}")
                        st.caption("CV attachment uses your selected verified CV file. Nothing is sent until you approve.")
                    except Exception as exc:
                        st.warning(f"Could not build preview: {exc}")
            elif reason == "ready_80_manual":
                with st.expander("Prepared application details (manual/form)", expanded=False):
                    st.write("No verified application email was found. Use the direct job link to apply.")
                    st.write("Verified profile: Muhammad Adil / Karachi, Pakistan / configured email-phone-links.")
                    st.caption("If you approve form submit, NOVA will attempt safe autofill only and stop on CAPTCHA/login/unknown form.")

            cols = st.columns(3)
            with cols[0]:
                if reason == "ready_80_email":
                    if st.button("✅ Approve & Send Gmail", key=f"aa_ready_send_{job_id}", type="primary", use_container_width=True):
                        from core.applications import ApplicationError
                        from dashboard.autopilot import build_auto_apply
                        try:
                            with st.spinner("Sending approved application..."):
                                record = build_auto_apply(data).approve(job_id)
                        except ApplicationError as exc:
                            st.error(str(exc))
                        except Exception as exc:
                            st.error(f"Could not apply: {exc}")
                        else:
                            if record is None:
                                st.info("This job was already applied to.")
                            else:
                                st.success(f"Application sent to {record.recipient_email}.")
                            st.cache_data.clear(); st.rerun()
                else:
                    if st.button("✅ Approve Form Submit (safe)", key=f"aa_ready_form_{job_id}", type="primary", use_container_width=True):
                        from dashboard.autopilot import build_auto_apply
                        try:
                            with st.spinner("Attempting approved form submission..."):
                                ok = build_auto_apply(data)._try_web_form_apply(job)
                        except Exception as exc:
                            ok = False
                            st.error(f"Form submit failed: {exc}")
                        if ok:
                            build_auto_apply(data)._approvals.decide_for_job(job_id, "approved", decided_by="user")
                            st.success("Form submission completed (verified by automation result).")
                            st.cache_data.clear(); st.rerun()
                        else:
                            st.warning("Could not auto-submit form (CAPTCHA/login/unsupported). Use Open Link and Mark as Applied.")
            with cols[1]:
                if st.button("Mark as Applied (manual)", key=f"aa_ready_mark_{job_id}", use_container_width=True):
                    from dashboard.autopilot import build_auto_apply
                    try:
                        build_auto_apply(data).mark_applied(int(job_id))
                    except Exception as exc:
                        st.error(str(exc))
                    else:
                        st.success("Marked as applied.")
                        st.cache_data.clear(); st.rerun()
            with cols[2]:
                if st.button("Skip / Cancel", key=f"aa_ready_cancel_{job_id}", use_container_width=True):
                    from dashboard.autopilot import build_auto_apply
                    build_auto_apply(data).reject(int(job_id))
                    st.cache_data.clear(); st.rerun()
            st.divider()
def _render_pending(data: DashboardData) -> None:
    ui.section("Pending Review (70–79%)")
    pending = data.pending_jobs(limit=30)
    if not pending:
        st.success("Nothing in the review band — all qualifying jobs were handled automatically.")
        return

    st.caption(
        f"{len(pending)} job(s) scored 70–79%. Read the briefing, then Confirm & Apply "
        "or Cancel. Jobs below 70% never appear here."
    )
    for item in pending:
        job_id = int(item["job_id"])
        score = item.get("match_score")
        score_text = f"{score:.0f}%" if isinstance(score, (int, float)) else "—"
        reason = item.get("reason") or "low_match"

        with st.container():
            st.markdown(
                f"#### {item.get('title') or 'Untitled role'} "
                f"<span class='nova-pill nova-pill--review'>Review {score_text}</span>",
                unsafe_allow_html=True,
            )
            st.markdown(
                f"**{item.get('company') or 'Unknown company'}** · "
                f"{item.get('location') or 'Location not stated'} · match **{score_text}**"
            )
            if item.get("note"):
                st.caption(item["note"])
            ui.job_link_button(
                item.get("url") or "",
                label="🔗 Open Link",
                key=f"aa_pending_link_{job_id}",
                title=item.get("title") or "",
                company=item.get("company") or "",
                description=item.get("description") or "",
                allow_search_fallback=False,
                prefer_chrome=True,
            )

            _summary_for(data, job_id, f"aa_pending_{job_id}")

            if reason == "no_email":
                job_cards.render_manual_apply(
                    item,
                    data,
                    key_prefix=f"aa_pending_manual_{job_id}",
                    show_summary=False,
                    show_cancel=True,
                )
            else:
                confirm, cancel = st.columns(2)
                with confirm:
                    if st.button(
                        "✅ Apply Now",
                        key=f"aa_confirm_{job_id}",
                        type="primary",
                        use_container_width=True,
                    ):
                        from core.applications import ApplicationError
                        from dashboard.autopilot import build_auto_apply

                        try:
                            with st.spinner("Sending your tailored email + CV…"):
                                build_auto_apply(data).approve(job_id)
                        except ApplicationError as exc:
                            st.error(str(exc))
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"Could not apply: {exc}")
                        else:
                            st.success("Application sent with your CV attached.")
                            st.cache_data.clear()
                            st.rerun()
                with cancel:
                    if st.button(
                        "⏭ Skip / Cancel",
                        key=f"aa_cancel_{job_id}",
                        use_container_width=True,
                    ):
                        from dashboard.autopilot import build_auto_apply

                        build_auto_apply(data).reject(job_id)
                        st.cache_data.clear()
                        st.rerun()
            st.divider()


def _render_manual(data: DashboardData) -> None:
    manual = data.manual_apply_jobs(limit=30)
    if not manual:
        return
    ui.section("Manual apply required (80%+)")
    st.caption(
        "These jobs match your CV strongly but no application email was found. "
        "Open the real job link, apply manually, then press **Mark as Applied**."
    )
    for item in manual:
        with st.container():
            job_cards.render_manual_apply(
                item,
                data,
                key_prefix=f"aa_manual_{int(item['job_id'])}",
            )
            st.divider()


def _render_voice(data: DashboardData) -> None:
    settings = get_settings()
    ui.voice_alert_for_notifications(
        data.notifications_repository.get_all(limit=20),
        enabled=bool(settings.notify_voice_enabled),
        key_prefix="auto_apply_voice",
    )


def render(data: DashboardData, monitor: MonitoringService | None = None) -> None:
    ui.hero(
        "Auto-Apply",
        "80-100% jobs are prepared for approval; 70-79% wait for your Confirm / Cancel.",
        "AUTO",
    )
    if monitor is not None:
        status = monitor.status()
        st.info(
            f"**Job Monitoring:** {'🟢 ACTIVE' if status.enabled else '⚪ IDLE'} "
            f"(background cycle). **Auto-Apply workflow:** "
            f"{'ON' if get_settings().auto_apply_enabled else 'OFF'} "
            f"(separate setting)."
        )
    _render_rules()
    _render_ready(data)
    _render_voice(data)

    ui.section("Actions")
    left, right, junk = st.columns(3)
    with left:
        if st.button("⚡ Score & auto-apply newest jobs", type="primary", use_container_width=True):
            from dashboard.autopilot import build_auto_apply

            with st.spinner("Scoring jobs against your CV and applying to 80%+ matches…"):
                try:
                    try:
                        data.repair_job_urls()
                    except Exception:
                        pass
                    result = build_auto_apply(data).process(limit=200)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Auto-apply failed: {exc}")
                else:
                    st.success(
                        f"Scored {result.scored} · auto-applied {result.auto_applied} · "
                        f"review {result.pending_approvals} · manual {result.manual_required} · "
                        f"ignored {result.ignored} · ineligible {result.ineligible}"
                    )
                    st.rerun()
    with right:
        if st.button("⟳ Refresh", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
    with junk:
        if st.button("🗑️ Delete Low-Match & Junk Jobs (<70% / Stale)", use_container_width=True):
            result = data.cleanup_low_match_and_stale(today_only=bool(get_settings().today_only))
            st.cache_data.clear()
            st.success(
                f"Deleted {result['jobs_deleted']} low-match/stale job(s), "
                f"{result['approvals_deleted']} approval(s), {result['notifications_deleted']} old notification(s)."
            )
            st.rerun()

    _render_pending(data)
    _render_manual(data)

    ui.section("Recent automatic applications")
    frame = data.applications_dataframe(limit=50)
    if frame.empty:
        st.caption("No applications yet.")
        return
    auto = frame[frame["Status"].isin(["auto_sent", "sent", "manual"])]
    if auto.empty:
        st.caption("No automatic applications yet.")
    else:
        st.dataframe(
            auto.drop(columns=["Error"], errors="ignore"),
            use_container_width=True,
            hide_index=True,
            column_config={
                "Job URL": st.column_config.LinkColumn("Job URL", display_text="Open ↗"),
            },
        )
