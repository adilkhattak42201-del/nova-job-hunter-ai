"""Overview page: command centre for monitoring, auto-apply and activity."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService


def _jobs_over_time(jobs: pd.DataFrame) -> pd.DataFrame:
    """Aggregate jobs by calendar day of collection."""
    if jobs.empty or "Collected At" not in jobs:
        return pd.DataFrame(columns=["date", "count"])
    frame = jobs.copy()
    frame["Collected At"] = pd.to_datetime(frame["Collected At"], errors="coerce", utc=True)
    frame = frame.dropna(subset=["Collected At"])
    if frame.empty:
        return pd.DataFrame(columns=["date", "count"])
    grouped = (
        frame.groupby(frame["Collected At"].dt.date)
        .size()
        .reset_index(name="count")
        .rename(columns={"Collected At": "date"})
    )
    grouped["date"] = pd.to_datetime(grouped["date"])
    return grouped.sort_values("date")


def _render_master_control(monitor: MonitoringService, data: DashboardData) -> None:
    """Big ON / OFF control at the top of the overview."""
    status = monitor.status()
    settings = get_settings()
    metrics = data.metrics()
    left, right = st.columns([1.2, 2.8])
    with left:
        st.markdown(
            f"""
            <div class="nova-master nova-master--large">
              <div class="nova-master__label">Master monitoring</div>
              <div class="nova-master__state" style="color:{'#22C55E' if status.enabled else '#93A4C4'};">
                {'🟢 ACTIVE' if status.enabled else '⚪ IDLE'}
              </div>
              <div class="nova-master__hint">
                {'Scanning Gmail + WhatsApp + discovery' if status.enabled else 'Paused — turn ON to start hunting'}
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        toggle = st.toggle("START / STOP MONITORING", value=status.enabled, key="overview_monitor")
        if toggle != status.enabled:
            if toggle:
                monitor.start()
            else:
                monitor.stop()
            st.rerun()

        voice = st.toggle(
            "🔊 Voice Alerts",
            value=bool(settings.notify_voice_enabled),
            key="overview_voice_alerts",
            help="Read auto-apply and review notifications aloud in the browser.",
        )
        if voice != bool(settings.notify_voice_enabled):
            from dashboard.settings_store import build_updates, save_config

            try:
                save_config(build_updates({"notify_voice_enabled": voice}))
                st.success("Voice alert setting saved.")
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not save voice setting: {exc}")

        desktop = st.toggle(
            "🪟 Windows Popup Notifications",
            value=bool(getattr(settings, "notify_desktop_enabled", True)),
            key="overview_desktop_alerts",
            help="Show a Windows desktop toast when a new 80%+ job is auto-applied or a 70–79% job needs review.",
        )
        if desktop != bool(getattr(settings, "notify_desktop_enabled", True)):
            from dashboard.settings_store import build_updates, save_config

            try:
                save_config(build_updates({"notify_desktop_enabled": desktop}))
                st.success("Windows popup setting saved.")
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not save Windows popup setting: {exc}")
    with right:
        cols = st.columns(3)
        with cols[0]:
            ui.metric_card(
                "Auto-apply",
                "ON" if settings.auto_apply_enabled else "OFF",
                hint=f"{settings.auto_apply_threshold:.0f}% match threshold",
                icon="⚡",
                variant="green" if settings.auto_apply_enabled else "",
            )
        with cols[1]:
            ui.metric_card(
                "WhatsApp groups",
                f"{metrics.whatsapp_groups:,}",
                hint="Links saved in WhatsApp Groups",
                icon="💬",
            )
        with cols[2]:
            ui.metric_card(
                "Next run",
                (status.next_run_at or "—")[:19],
                hint=f"Every {status.interval_seconds}s",
                icon="→",
            )


def _render_quick_actions(data: DashboardData) -> None:
    """One-click actions for the most common tasks."""
    ui.section("Quick actions")
    cols = st.columns(4)
    with cols[0]:
        if st.button("▶ Run full cycle now", type="primary", use_container_width=True):
            from dashboard.autopilot import run_cycle

            with st.spinner("Scanning Gmail, WhatsApp and discovery sources…"):
                try:
                    result = run_cycle(data)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Cycle failed: {exc}")
                else:
                    st.success(
                        f"Done — {result.get('jobs_saved', 0)} saved, "
                        f"{result.get('auto_applied', 0)} auto-applied, "
                        f"{result.get('pending_approvals', 0)} pending."
                    )
                    st.rerun()
    with cols[1]:
        if st.button("📬 Check responses", use_container_width=True):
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
                    st.rerun()
    with cols[2]:
        if st.button("🔔 Approval inbox", use_container_width=True):
            st.session_state["nav"] = "Notifications"
            st.rerun()
    with cols[3]:
        if st.button("🔎 Search jobs", use_container_width=True):
            st.session_state["nav"] = "Job Search"
            st.rerun()


def render(data: DashboardData, monitor: MonitoringService | None = None) -> None:
    settings = get_settings()
    ui.hero(
        "Command Centre",
        "Live view of your job hunt — monitoring, auto-apply, approvals and replies.",
        "LIVE",
    )
    ui.voice_alert_for_notifications(
        data.notifications_repository.get_all(limit=20),
        enabled=bool(settings.notify_voice_enabled),
        key_prefix="overview_voice",
    )

    if monitor is not None:
        _render_master_control(monitor, data)

    metrics = data.metrics()
    jobs = data.jobs_dataframe()

    # --- Today's activity ---
    ui.section("Today's activity")
    col1, col2, col3, col4, col5, col6 = st.columns(6)
    with col1:
        ui.metric_card("Today's Jobs", f"{metrics.today_jobs:,}", hint="Collected today", icon="＋")
    with col2:
        ui.metric_card("Total Jobs", f"{metrics.total_jobs:,}", hint="All sources", icon="Σ")
    with col3:
        ui.metric_card(
            "Applications", f"{metrics.total_applications:,}",
            hint="Sent successfully", icon="✉", variant="green",
        )
    with col4:
        ui.metric_card(
            "Auto-Applied", f"{metrics.auto_applied:,}",
            hint="80%+ matches", icon="⚡", variant="green",
        )
    with col5:
        ui.metric_card(
            "Pending Approval", f"{metrics.pending_approvals:,}",
            hint="Confirm / Cancel", icon="◆", variant="amber",
        )
    with col6:
        ui.metric_card(
            "Replies", f"{metrics.responses:,}",
            hint="Employer responses", icon="↩",
        )

    # --- Source / quality ---
    ui.section("Sources & quality")
    col7, col8, col9, col10, col11 = st.columns(5)
    with col7:
        ui.metric_card("LinkedIn", f"{metrics.linkedin_jobs:,}", hint="Gmail alerts", icon="in")
    with col8:
        ui.metric_card("Indeed", f"{metrics.indeed_jobs:,}", hint="Gmail alerts", icon="id")
    with col9:
        ui.metric_card("WhatsApp", f"{metrics.whatsapp_jobs:,}", hint="Imported posts", icon="💬")
    with col10:
        ui.metric_card(
            "Needing Review", f"{metrics.jobs_needing_review:,}",
            hint="Low confidence", icon="!", variant="amber",
        )
    with col11:
        ui.metric_card(
            "Avg. Confidence", f"{metrics.average_confidence:.2f}",
            hint="Parsing quality", icon="◇", variant="green",
        )

    _render_quick_actions(data)

    # --- Charts ---
    ui.section("Distribution")
    left, right = st.columns([1, 1])
    with left:
        ui.donut_chart(metrics.platform_breakdown, title="Jobs by Platform", center_label="Jobs")
    with right:
        ui.donut_chart(metrics.status_breakdown, title="Emails by Status", center_label="Emails")

    ui.section("Trends & latest jobs")
    left, right = st.columns([1.3, 1])
    with left:
        ui.timeline_chart(_jobs_over_time(jobs), title="Jobs Collected Over Time")
    with right:
        latest = data.latest_jobs(limit=6)
        if latest:
            st.markdown("**Latest matches**")
            for job in latest:
                score = job.get("match_score")
                score_text = f" · {score:.0f}%" if isinstance(score, (int, float)) else ""
                st.markdown(
                    f"- **{job.get('title') or 'Untitled'}** — "
                    f"{job.get('company') or 'Unknown'}{score_text}"
                )
        else:
            st.caption("No jobs yet — turn monitoring ON or run a search.")

    ui.section("Interview & Recruiter Replies")
    interview_notes = [n for n in data.notifications_repository.get_all(limit=50) if getattr(n, "category", "") in {"interview", "response"}]
    if not interview_notes:
        st.caption("No interview/recruiter replies detected yet. NOVA checks Gmail during monitoring.")
    else:
        for note in interview_notes[:5]:
            st.success(f"**{note.title}**\n\n{note.description}")

    ui.section("Live Timeline / Time-Stamped Updates")
    today_only_timeline = st.toggle(
        "Today's Date Only (timeline)",
        value=bool(get_settings().today_only),
        key="overview_timeline_today_only",
    )
    events = data.timeline_events(limit=25, today_only=today_only_timeline)
    if not events:
        st.caption("No timestamped updates yet. Turn monitoring ON to start the auto-cycle.")
    else:
        for event in events:
            st.markdown(f"- **{event['time']}** — {event['icon']} {event['text']}")

    if metrics.last_run_at:
        ui.footer(f"Last collection run: {metrics.last_run_at}")
    else:
        ui.footer("No collection run recorded yet.")
