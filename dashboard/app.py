"""NOVA Job Hunter AI - Streamlit dashboard entry point (v5).

Run with::

    streamlit run dashboard/app.py

or use the ``run.bat`` launcher on Windows. The dashboard is the control room
for the whole automation: Gmail job alerts, WhatsApp group imports, authorized
job discovery, CV matching, 80%+ auto-apply, approval inbox and the NOVA chat
assistant.
"""

from __future__ import annotations

import atexit
from datetime import datetime

import streamlit as st

from config.logging_config import setup_logging
from config.settings import get_settings
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService
from dashboard.theme import COLORS, build_css

# --------------------------------------------------------------------------- #
# Page configuration (must be the first Streamlit call).
# --------------------------------------------------------------------------- #
st.set_page_config(
    page_title="NOVA Job Hunter AI",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="expanded",
)


# --------------------------------------------------------------------------- #
# Cached singletons
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner=False)
def get_data() -> DashboardData:
    """Build the read-only data service bound to the configured database."""
    return DashboardData.from_settings()


@st.cache_resource(show_spinner=False)
def get_monitor() -> MonitoringService:
    """Build the restart-safe monitoring service and resume it if enabled."""
    data = get_data()

    def _run_factory() -> dict:
        """Run one complete autopilot cycle and return a summary dict."""
        from dashboard.autopilot import run_cycle

        return run_cycle(data)

    monitor = MonitoringService(data.history_repository, _run_factory)
    monitor.resume_if_enabled()
    atexit.register(monitor.stop)
    return monitor


# --------------------------------------------------------------------------- #
# Navigation
# --------------------------------------------------------------------------- #
_PAGES = [
    "Overview",
    "Agent Chat",
    "WhatsApp Groups",
    "Job Search",
    "Jobs for Others",
    "Jobs",
    "Job Details",
    "Auto-Apply",
    "Apply",
    "Application History",
    "Notifications",
    "Email History",
    "Processing Status",
    "Monitoring",
    "My Career Profile",
    "Settings",
    "Export",
]


def _sync_master_toggle(monitor: MonitoringService) -> None:
    """Keep the sidebar ON/OFF toggle in sync with the persisted monitor state."""
    status = monitor.status()
    if "master_monitor_toggle" not in st.session_state:
        st.session_state["master_monitor_toggle"] = status.enabled
    elif st.session_state["master_monitor_toggle"] != status.enabled:
        # The monitor was changed elsewhere (chat action / Monitoring page).
        st.session_state["master_monitor_toggle"] = status.enabled


def _render_sidebar(monitor: MonitoringService, data: DashboardData) -> str:
    """Draw the branded sidebar and return the selected page name."""
    settings = get_settings()
    status = monitor.status()
    _sync_master_toggle(monitor)

    with st.sidebar:
        st.markdown(
            f"""
            <div style="display:flex;align-items:center;gap:0.65rem;padding:0.35rem 0 0.9rem;">
              <div style="width:40px;height:40px;border-radius:12px;display:grid;place-items:center;
                          background:linear-gradient(135deg,{COLORS['primary']},{COLORS['success']});
                          font-size:1.25rem;">💼</div>
              <div>
                <div style="font-weight:800;font-size:1.05rem;line-height:1.1;">NOVA</div>
                <div style="color:{COLORS['text_muted']};font-size:0.75rem;">Job Hunter AI · v5</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # --- Master ON / OFF switch ---
        st.markdown(
            f"""
            <div class="nova-master">
              <div class="nova-master__label">Master control</div>
              <div class="nova-master__state" style="color:{COLORS['success'] if status.enabled else COLORS['text_muted']};">
                {'🟢 Monitoring Active' if status.enabled else '⚪ Monitoring Idle'}
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        toggle = st.toggle(
            "START / STOP MONITORING",
            key="master_monitor_toggle",
            help="ON: scan Gmail, WhatsApp and discovery sources, then auto-apply 80%+ matches.",
        )
        if toggle != status.enabled:
            if toggle:
                monitor.start()
            else:
                monitor.stop()
            st.rerun()

        if status.next_run_at:
            st.caption(f"Next run: {status.next_run_at[:19]}")
        st.caption(
            f"Auto-apply: {'ON' if settings.auto_apply_enabled else 'OFF'} · "
            f"{settings.auto_apply_threshold:.0f}% threshold"
        )

        if st.button("⟳ Refresh data", use_container_width=True):
            st.cache_data.clear()
            st.session_state["last_refresh"] = datetime.now().strftime("%H:%M:%S")
            st.rerun()

        st.divider()
        page = st.radio("Navigation", _PAGES, label_visibility="collapsed", key="nav")

        # --- Unread notification badge ---
        try:
            unread = sum(
                1 for note in data.notifications_repository.get_all(limit=200)
                if not note.is_read
            )
        except Exception:  # noqa: BLE001 - badge must never break the sidebar
            unread = 0
        if unread:
            st.caption(f"🔔 {unread} unread notification(s)")

        st.divider()
        st.caption(f"Last refresh: {st.session_state.get('last_refresh', '—')}")
        st.caption("Privacy: no LinkedIn login or personal data upload.")
        return page


def _dispatch(page: str, data: DashboardData, monitor: MonitoringService) -> None:
    """Route to the selected page view."""
    from dashboard.views import (
        agent_chat_view,
        application_history,
        applications,
        auto_apply_view,
        export_view,
        history,
        jobs,
        monitoring,
        notifications_view,
        others_view,
        overview,
        profile_view,
        search,
        settings_view,
        status,
        whatsapp_view,
    )

    if page == "Overview":
        overview.render(data, monitor)
    elif page == "Agent Chat":
        agent_chat_view.render(data, monitor)
    elif page == "WhatsApp Groups":
        whatsapp_view.render(data, monitor)
    elif page == "Job Search":
        search.render(data)
    elif page == "Jobs for Others":
        others_view.render(data)
    elif page == "Jobs":
        jobs.render(data)
    elif page == "Job Details":
        from dashboard.views import job_detail_view
        job_detail_view.render(data)
    elif page == "Auto-Apply":
        auto_apply_view.render(data, monitor)
    elif page == "Apply":
        applications.render(data)
    elif page == "Application History":
        application_history.render(data)
    elif page == "Email History":
        history.render(data)
    elif page == "Processing Status":
        status.render(data, monitor)
    elif page == "Monitoring":
        monitoring.render(data, monitor)
    elif page == "Notifications":
        notifications_view.render_notification_center(data, monitor)
    elif page == "My Career Profile":
        profile_view.render(data)
    elif page == "Settings":
        settings_view.render(data)
    elif page == "Export":
        export_view.render(data)


def main() -> None:
    """Application entry point."""
    settings = get_settings()
    setup_logging(settings.logs_dir, settings.log_level)

    st.markdown(build_css(), unsafe_allow_html=True)

    data = get_data()
    try:
        if not st.session_state.get("_nova_urls_repaired"):
            data.repair_job_urls()
            st.session_state["_nova_urls_repaired"] = True
    except Exception:
        pass
    monitor = get_monitor()

    page = _render_sidebar(monitor, data)
    _dispatch(page, data, monitor)


main()
