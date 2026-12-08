"""Notification centre + review inbox (v5).

Three jobs in one page:

1. **Review & Confirm (70–79 %)** — jobs in the review band, each with a
   multilingual briefing and **Confirm & Apply** / **Cancel**.
2. **Manual apply required (80 %+)** — strong matches without an email, with a
   real clickable job link and **Mark as Applied**.
3. **Live notifications** — auto-apply confirmations, replies, WhatsApp imports
   and system messages, with WhatsApp / Email / Voice switches.
"""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard import job_cards
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService
from dashboard.settings_store import build_updates, effective_values, save_config


def _save_channel(key: str, value: bool) -> None:
    try:
        save_config(build_updates({key: value}))
        # ``save_config`` resets the settings cache; no need to drop cached
        # resources (doing so would restart the monitor thread).
        st.success("Notification preference saved.")
    except Exception as exc:  # noqa: BLE001
        st.error(f"Could not save preference: {exc}")


def _render_channels() -> None:
    """WhatsApp / Email / Voice notification switches."""
    current = effective_values()
    ui.section("Notification channels")
    left, middle, right = st.columns(3)
    with left:
        whatsapp = st.toggle(
            "WhatsApp alerts",
            value=bool(current.get("notify_whatsapp_enabled")),
            key="notify_whatsapp_toggle",
            help="Show click-to-send WhatsApp alert links for new matches.",
        )
        if whatsapp != bool(current.get("notify_whatsapp_enabled")):
            _save_channel("notify_whatsapp_enabled", whatsapp)
    with middle:
        email = st.toggle(
            "Email alerts",
            value=bool(current.get("notify_email_enabled")),
            key="notify_email_toggle",
            help="Send a short Gmail alert to your contact email after auto-apply events.",
        )
        if email != bool(current.get("notify_email_enabled")):
            _save_channel("notify_email_enabled", email)
    with right:
        voice = st.toggle(
            "Voice alerts",
            value=bool(current.get("notify_voice_enabled")),
            key="notify_voice_toggle",
            help="Read auto-apply and review alerts aloud in the browser (Web Speech API).",
        )
        if voice != bool(current.get("notify_voice_enabled")):
            _save_channel("notify_voice_enabled", voice)
    st.caption(
        "WhatsApp alerts open a pre-filled wa.me link — NOVA never reads or uploads "
        "your WhatsApp account. Email alerts use your already-connected Gmail account. "
        "Voice alerts run entirely in your browser."
    )


def _summary_for(data: DashboardData, job_id: int, key_prefix: str) -> None:
    job = data.jobs_repository.get_job(int(job_id))
    if job is None:
        return
    with st.expander("🧠 Job briefing (English / Roman Urdu / Urdu)", expanded=False):
        job_cards.render_language_summary(job, key_prefix=key_prefix)



def _render_ready_inbox(data: DashboardData) -> None:
    """Ready for Approval queue (80-100%)."""
    ui.section("Ready for Approval (80-100%)")
    ready = data.ready_jobs(limit=30)
    if not ready:
        st.info("No 80-100% jobs waiting for approval.")
        return
    for item in ready:
        job_id = int(item["job_id"])
        score = item.get("match_score")
        score_text = f"{float(score):.0f}%" if isinstance(score, (int, float)) else "N/A"
        reason = item.get("reason") or "ready_80_email"
        with st.container():
            st.markdown(f"#### {item.get('title') or 'Untitled role'}  <span class='nova-pill nova-pill--success'>Ready {score_text}</span>", unsafe_allow_html=True)
            st.markdown(f"**{item.get('company') or 'Unknown company'}** — {item.get('location') or 'Location not stated'} — match **{score_text}**")
            if item.get("note"):
                st.caption(item["note"])
            ui.job_link_button(item.get("url") or "", label="🔗 Open Link", key=f"notif_ready_link_{job_id}", title=item.get("title") or "", company=item.get("company") or "", description=item.get("description") or "", allow_search_fallback=False, prefer_chrome=True)
            cols = st.columns(2)
            with cols[0]:
                if reason == "ready_80_email":
                    if st.button("✅ Approve & Send Gmail", key=f"notif_ready_send_{job_id}", type="primary", use_container_width=True):
                        from core.applications import ApplicationError
                        from dashboard.autopilot import build_auto_apply
                        try:
                            record = build_auto_apply(data).approve(job_id)
                        except Exception as exc:
                            st.error(str(exc))
                        else:
                            st.success("Approved and sent." if record else "Already applied.")
                            st.cache_data.clear(); st.rerun()
                else:
                    if st.button("Mark as Applied", key=f"notif_ready_mark_{job_id}", use_container_width=True):
                        from dashboard.autopilot import build_auto_apply
                        build_auto_apply(data).mark_applied(job_id)
                        st.cache_data.clear(); st.rerun()
            with cols[1]:
                if st.button("Skip / Cancel", key=f"notif_ready_cancel_{job_id}", use_container_width=True):
                    from dashboard.autopilot import build_auto_apply
                    build_auto_apply(data).reject(job_id)
                    st.cache_data.clear(); st.rerun()
            st.divider()

def _render_approval_inbox(data: DashboardData) -> None:
    """Confirm / Cancel queue for jobs in the 70-79 % review band."""
    ui.section("Pending Review (70–79%)")
    pending = data.pending_jobs(limit=50)
    if not pending:
        st.success("No jobs in the review band. 80%+ matches are applied automatically.")
        return

    st.caption(
        f"{len(pending)} job(s) scored 70–79%. Read the briefing, then Confirm & Apply "
        "or Cancel. Jobs below 70% are hidden."
    )
    for item in pending:
        job_id = int(item["job_id"])
        score = item.get("match_score")
        score_text = f"{score:.0f}%" if isinstance(score, (int, float)) else "—"
        reason = item.get("reason") or "low_match"
        badge = {
            "low_match": "Review 70–79%",
            "no_email": "Manual link",
            "send_failed": "Send failed",
            "auto_disabled": "Auto-apply is OFF",
        }.get(reason, reason)

        with st.container():
            st.markdown(
                f"#### {item.get('title') or 'Untitled role'} "
                f"<span class='nova-pill nova-pill--review'>{badge}</span>",
                unsafe_allow_html=True,
            )
            st.markdown(
                f"**{item.get('company') or 'Unknown company'}** · "
                f"{item.get('location') or 'Location not stated'} · match **{score_text}**"
            )
            if item.get("note"):
                st.caption(item["note"])
            if item.get("email"):
                st.caption(f"Application email: {item['email']}")
            ui.job_link_button(
                item.get("url") or "",
                label="🔗 Open Link",
                key=f"notif_pending_link_{job_id}",
                title=item.get("title") or "",
                company=item.get("company") or "",
                description=item.get("description") or "",
                allow_search_fallback=False,
                prefer_chrome=True,
            )

            _summary_for(data, job_id, f"notif_pending_{job_id}")

            if reason == "no_email":
                job_cards.render_manual_apply(
                    item,
                    data,
                    key_prefix=f"notif_pending_manual_{job_id}",
                    show_summary=False,
                    show_cancel=True,
                )
            else:
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    if st.button(
                        "✅ Apply Now",
                        key=f"approve_{job_id}",
                        type="primary",
                        use_container_width=True,
                    ):
                        from core.applications import ApplicationError
                        from dashboard.autopilot import build_auto_apply

                        try:
                            with st.spinner("Sending your tailored email + CV…"):
                                record = build_auto_apply(data).approve(job_id)
                        except ApplicationError as exc:
                            st.error(str(exc))
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"Could not apply: {exc}")
                        else:
                            if record is None:
                                st.info("This job was already applied to.")
                            else:
                                st.success(
                                    f"Application sent to {record.recipient_email} "
                                    "with your CV attached."
                                )
                            st.cache_data.clear()
                            st.rerun()
                with cancel_col:
                    if st.button(
                        "⏭ Skip / Cancel", key=f"reject_{job_id}", use_container_width=True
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
        "Strong matches without an application email. Open the real job link, apply "
        "manually, then press **Mark as Applied**."
    )
    for item in manual:
        with st.container():
            job_cards.render_manual_apply(
                item,
                data,
                key_prefix=f"notif_manual_{int(item['job_id'])}",
            )
            st.divider()


def _render_notifications(data: DashboardData) -> None:
    repo = data.notifications_repository
    notifications = repo.get_all(limit=100)

    interview_notes = [n for n in notifications if getattr(n, "category", "") in {"interview", "response"}]
    if interview_notes:
        ui.section("Interview & Recruiter Replies")
        for note in interview_notes[:8]:
            st.success(f"**{note.title}**\n\n{note.description}\n\n_Time: {str(note.timestamp)[:19]}_")

    ui.section("Live notifications")
    if not notifications:
        st.info("No notifications yet. Run a cycle or turn monitoring ON.")
        return

    unread = sum(1 for note in notifications if not note.is_read)
    left, middle, right = st.columns([1.2, 1.2, 2])
    with left:
        if st.button("Mark all as read", use_container_width=True):
            repo.mark_all_as_read()
            st.rerun()
    with middle:
        st.metric("Unread", unread)
    with right:
        category = st.selectbox(
            "Filter category",
            ["All", *sorted({note.category for note in notifications})],
            key="notif_category_filter",
        )

    for note in notifications:
        if category != "All" and note.category != category:
            continue
        icon = "🔴" if not note.is_read else "🟢"
        with st.expander(f"{icon} [{note.category.upper()}] {note.title} — {str(note.timestamp)[:19]}"):
            st.write(note.description)
            st.caption(f"Related: {note.related_item_id or '—'}")
            actions = st.columns([1, 1, 3])
            with actions[0]:
                if not note.is_read:
                    if st.button("Mark as read", key=f"read_{note.id}"):
                        repo.mark_as_read(note.id)
                        st.rerun()
            with actions[1]:
                if st.button("🗑 Delete", key=f"delete_{note.id}"):
                    repo.delete(note.id)
                    st.rerun()

    ui.section("Clean up")
    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button("🗑️ Delete Low-Match & Junk Jobs (<70% / Stale)", use_container_width=True):
            result = data.cleanup_low_match_and_stale(today_only=bool(get_settings().today_only))
            st.cache_data.clear()
            st.success(
                f"Deleted {result['jobs_deleted']} low-match/stale job(s), "
                f"{result['approvals_deleted']} approval(s), {result['notifications_deleted']} old notification(s)."
            )
            st.rerun()
    with col2:
        if st.button("🧹 Clean stale old logs", use_container_width=True):
            deleted = repo.clear_stale(keep_today_local=True)
            try:
                from dashboard.autopilot import build_auto_apply
                build_auto_apply(data).cleanup_pending()
            except Exception:
                pass
            st.cache_data.clear()
            st.success(f"Cleaned {deleted:,} old notification(s)/logs.")
            st.rerun()
    with col3:
        if ui.danger_zone(
            "Clear notifications + pending queue",
            f"This deletes all {len(notifications):,} notification(s), every pending "
            "approval and the jobs waiting in the review queue. Sent applications are kept "
            "in Application History.",
            button_label="🗑 Clear notifications & pending",
            key="notifications_clear",
        ):
            deleted = repo.clear_all()
            approvals_deleted, jobs_deleted = data.clear_pending()
            st.cache_data.clear()
            st.success(
                f"Deleted {deleted:,} notification(s), {approvals_deleted:,} pending "
                f"approval(s) and {jobs_deleted:,} pending job(s)."
            )
            st.rerun()


def render_notification_center(
    data: DashboardData, monitor: MonitoringService | None = None
) -> None:
    settings = get_settings()
    ui.hero(
        "Notifications",
        "Confirm 70–79% matches, apply manually to 80%+ jobs without an email, and review alerts.",
        "INBOX",
    )
    ui.voice_alert_for_notifications(
        data.notifications_repository.get_all(limit=20),
        enabled=bool(settings.notify_voice_enabled),
        key_prefix="notifications_voice",
    )
    _render_channels()
    _render_ready_inbox(data)
    _render_approval_inbox(data)
    _render_manual(data)
    _render_notifications(data)
