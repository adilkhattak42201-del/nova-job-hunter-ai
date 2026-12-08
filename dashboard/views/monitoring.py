"""Monitoring page: master START / STOP and autopilot settings (v5)."""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.monitor import DEFAULT_INTERVAL_SECONDS, MIN_INTERVAL_SECONDS, MonitoringService


def _render_status_cards(status) -> None:
    cols = st.columns(5)
    with cols[0]:
        ui.metric_card(
            "Master state",
            "🟢 ACTIVE" if status.enabled else "⚪ IDLE",
            hint="Gmail + WhatsApp + discovery",
            icon="◉",
            variant="green" if status.enabled else "",
        )
    with cols[1]:
        ui.metric_card("Interval", f"{status.interval_seconds}s", icon="⏱")
    with cols[2]:
        ui.metric_card("Runs completed", f"{status.run_count:,}", icon="⟳")
    with cols[3]:
        ui.metric_card("Next run", (status.next_run_at or "—")[:19], icon="→")
    with cols[4]:
        ui.metric_card(
            "Last run",
            (status.last_run_at or "—")[:19],
            hint=status.last_error or "",
            icon="✓",
            variant="amber" if status.last_error else "",
        )


def render(data: DashboardData, monitor: MonitoringService) -> None:
    settings = get_settings()
    ui.hero(
        "Monitoring",
        "Master ON / OFF for the autonomous job hunter: Gmail, WhatsApp, discovery and 80%+ auto-apply.",
        "AUTOPILOT",
    )

    status = monitor.status()
    _render_status_cards(status)

    ui.section("Master control")
    left, right = st.columns([1, 2])
    with left:
        st.markdown(
            f"""
            <div class="nova-master nova-master--large">
              <div class="nova-master__label">Master monitoring</div>
              <div class="nova-master__state" style="color:{'#22C55E' if status.enabled else '#93A4C4'};">
                {'🟢 Monitoring Active' if status.enabled else '⚪ Monitoring Idle'}
              </div>
              <div class="nova-master__hint">
                {'Every cycle: Gmail alerts → WhatsApp inbox → discovery → CV score → auto-apply / approval.' if status.enabled else 'Turn ON to start hunting automatically.'}
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        toggle = st.toggle(
            "START / STOP MONITORING",
            value=status.enabled,
            key="monitoring_master_toggle",
        )
        if toggle != status.enabled:
            if toggle:
                monitor.start()
                st.success("Monitoring started.")
            else:
                monitor.stop()
                st.success("Monitoring stopped.")
            st.rerun()

    with right:
        interval = st.number_input(
            "Cycle interval (seconds)",
            min_value=MIN_INTERVAL_SECONDS,
            max_value=86_400,
            value=int(status.interval_seconds or DEFAULT_INTERVAL_SECONDS),
            step=30,
            help="How often to scan Gmail, the WhatsApp inbox and discovery sources.",
            key="monitor_interval",
        )
        st.caption(
            f"Auto-apply is {'ON' if settings.auto_apply_enabled else 'OFF'} at "
            f"**{settings.auto_apply_threshold:.0f}%** · "
            f"Location rule: **{'Karachi + Remote' if settings.strict_location_filter else 'All'}** · "
            f"Autopilot roles: {', '.join(settings.autopilot_roles) or '—'}"
        )
        if st.button("Apply interval", use_container_width=False):
            monitor.start(int(interval))
            st.success(f"Interval set to {int(interval)}s.")
            st.rerun()

    ui.section("Run once")
    buttons = st.columns(3)
    with buttons[0]:
        if st.button("▶ Run full cycle now", type="primary", use_container_width=True):
            with st.spinner("Running Gmail + WhatsApp + discovery + auto-apply…"):
                result = monitor.run_now()
            if result.get("error"):
                st.error(f"Run failed: {result['error']}")
            else:
                st.success(
                    f"Saved {result.get('jobs_saved', 0)} · "
                    f"auto-applied {result.get('auto_applied', 0)} · "
                    f"pending {result.get('pending_approvals', 0)} · "
                    f"WhatsApp {result.get('whatsapp_jobs', 0)}"
                )
            st.rerun()
    with buttons[1]:
        if st.button("⭯ Refresh", use_container_width=True):
            st.rerun()
    with buttons[2]:
        if st.button("🔔 Open approvals", use_container_width=True):
            st.session_state["nav"] = "Notifications"
            st.rerun()

    ui.section("Last run summary")
    summary = status.last_summary
    if summary:
        cols = st.columns(5)
        with cols[0]:
            ui.metric_card("Jobs saved", summary.get("jobs_saved", 0), icon="＋", variant="green")
        with cols[1]:
            ui.metric_card("Auto-applied", summary.get("auto_applied", 0), icon="⚡", variant="green")
        with cols[2]:
            ui.metric_card("Pending approval", summary.get("pending_approvals", 0), icon="◆", variant="amber")
        with cols[3]:
            ui.metric_card("WhatsApp jobs", summary.get("whatsapp_jobs", 0), icon="💬")
        with cols[4]:
            ui.metric_card("Duplicates", summary.get("duplicates_skipped", 0), icon="≡")
        if summary.get("discovery_role"):
            st.caption(f"Discovery role this cycle: **{summary['discovery_role']}**")
        if summary.get("errors"):
            with st.expander(f"Warnings ({len(summary['errors'])})", expanded=False):
                for error in summary["errors"]:
                    st.warning(error)
        with st.expander("Raw summary", expanded=False):
            st.json(summary)
    else:
        st.caption("No monitoring run has completed yet.")

    st.info(
        "Monitoring runs inside the dashboard process and stores its state in the "
        "database, so it resumes automatically after a restart. Each cycle is fully "
        "isolated: a missing Gmail token or an unreachable provider is reported as a "
        "warning and never stops the other sources."
    )
