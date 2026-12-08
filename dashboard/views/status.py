"""Processing Status page: pipeline health and sync-state overview."""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService


def render(data: DashboardData, monitor: MonitoringService) -> None:
    ui.hero("Processing Status", "System health, sync state and pipeline outcomes.", "STATUS")

    metrics = data.metrics()
    status = monitor.status()

    # --- Health cards ---
    cols = st.columns(4)
    with cols[0]:
        ui.metric_card(
            "Monitoring",
            "Active" if status.enabled else "Idle",
            hint=f"Every {status.interval_seconds}s" if status.enabled else "Not scheduled",
            icon="◉",
            variant="green" if status.enabled else "",
        )
    with cols[1]:
        ui.metric_card("Emails Processed", f"{metrics.total_emails:,}", icon="✉")
    with cols[2]:
        ui.metric_card("Last Run", (status.last_run_at or "—")[:19], icon="⏱")
    with cols[3]:
        ui.metric_card(
            "Last Error",
            "None" if not status.last_error else "See below",
            hint="" if not status.last_error else "",
            icon="▲",
        )

    if status.last_error:
        st.error(f"Last monitoring run failed: {status.last_error}")

    # --- Status breakdown ---
    ui.section("Email Processing Outcomes")
    left, right = st.columns([1, 1.2])
    with left:
        ui.donut_chart(metrics.status_breakdown, title="Emails by Status", center_label="Emails")
    with right:
        state = data.history_repository.all_state()
        st.markdown("**Sync state (restart-safe)**")
        display_keys = [
            "last_run_at",
            "last_history_id",
            "last_message_id",
            "total_processed",
        ]
        rows = {key: state.get(key, "—") or "—" for key in display_keys}
        st.table(rows)
        if not any(state.get(k) for k in display_keys):
            st.caption("No sync markers written yet.")

    # --- Configuration snapshot ---
    ui.section("Active Configuration")
    settings = get_settings()
    config = {
        "Database": settings.resolved_database_url,
        "Gmail query": settings.gmail_query,
        "Trusted senders": ", ".join(settings.gmail_trusted_senders),
        "Incremental sync": settings.sync_incremental,
        "Max retries": settings.sync_max_retries,
        "Retry backoff (s)": settings.sync_retry_backoff,
        "Min confidence": settings.min_confidence,
        "Log level": settings.log_level,
    }
    st.dataframe(
        {"Setting": list(config.keys()), "Value": [str(v) for v in config.values()]},
        use_container_width=True,
        hide_index=True,
    )
