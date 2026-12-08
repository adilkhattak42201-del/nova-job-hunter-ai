"""Settings page: Gmail filters, trusted senders and collection preferences."""

from __future__ import annotations

import streamlit as st

from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.settings_store import (
    CONFIG_PATH,
    SETTING_SPECS,
    build_updates,
    effective_values,
    env_overrides,
    save_config,
)


def _render_field(spec, current):
    """Render the correct widget for a setting spec."""
    key = f"setting_{spec.key}"
    if spec.kind == "bool":
        return st.toggle(spec.label, value=bool(current), help=spec.help, key=key)
    if spec.kind == "int":
        return st.number_input(
            spec.label, value=int(current), step=1, help=spec.help, key=key
        )
    if spec.kind == "float":
        return st.number_input(
            spec.label, value=float(current), step=0.1, format="%.2f", help=spec.help, key=key
        )
    if spec.kind == "list":
        value = current if isinstance(current, (list, tuple)) else [current]
        text = st.text_area(
            f"{spec.label} (comma-separated)", value=", ".join(map(str, value)),
            help=spec.help, key=key,
        )
        return [item.strip() for item in text.split(",") if item.strip()]
    if spec.key == "gmail_query":
        return st.text_area(spec.label, value=str(current), help=spec.help, key=key, height=90)
    if spec.key == "gemini_api_key":
        return st.text_input(
            spec.label, value=str(current), help=spec.help, key=key, type="password"
        )
    if spec.key == "log_level":
        options = ["DEBUG", "INFO", "WARNING", "ERROR"]
        index = options.index(current) if current in options else 1
        return st.selectbox(spec.label, options, index=index, help=spec.help, key=key)
    return st.text_input(spec.label, value=str(current), help=spec.help, key=key)


def render(data: DashboardData) -> None:
    ui.hero("Settings", "Gmail filters, trusted senders and collection preferences.", "CONFIG")

    current = effective_values()
    shadowed = env_overrides()

    if shadowed:
        st.warning(
            "These settings are currently overridden by environment variables and cannot be "
            f"changed here: {', '.join(sorted(shadowed))}."
        )

    with st.form("nova_settings"):
        st.markdown("**Gmail & collection**")
        gmail_specs = [s for s in SETTING_SPECS if s.section == "gmail"]
        sync_specs = [s for s in SETTING_SPECS if s.section == "sync"]
        gemini_specs = [s for s in SETTING_SPECS if s.section == "gemini"]
        discovery_specs = [s for s in SETTING_SPECS if s.section == "discovery"]
        applicant_specs = [s for s in SETTING_SPECS if s.section == "applicant"]
        notify_specs = [s for s in SETTING_SPECS if s.section == "notifications"]
        log_specs = [s for s in SETTING_SPECS if s.section == "logging"]

        values: dict = {}
        left, right = st.columns(2)
        for index, spec in enumerate(gmail_specs):
            column = left if index % 2 == 0 else right
            with column:
                values[spec.key] = _render_field(spec, current[spec.key])

        st.markdown("**Sync & quality**")
        left, right = st.columns(2)
        for index, spec in enumerate(sync_specs):
            column = left if index % 2 == 0 else right
            with column:
                values[spec.key] = _render_field(spec, current[spec.key])

        st.markdown("**Gemini AI CV matching**")
        left, right = st.columns(2)
        for index, spec in enumerate(gemini_specs):
            column = left if index % 2 == 0 else right
            with column:
                values[spec.key] = _render_field(spec, current[spec.key])

        st.markdown("**Job discovery**")
        left, right = st.columns(2)
        for index, spec in enumerate(discovery_specs):
            column = left if index % 2 == 0 else right
            with column:
                values[spec.key] = _render_field(spec, current[spec.key])

        st.markdown("**Applicant profile (application emails)**")
        left, right = st.columns(2)
        for index, spec in enumerate(applicant_specs):
            column = left if index % 2 == 0 else right
            with column:
                values[spec.key] = _render_field(spec, current[spec.key])

        st.markdown("**Notifications & voice alerts**")
        left, right = st.columns(2)
        for index, spec in enumerate(notify_specs):
            column = left if index % 2 == 0 else right
            with column:
                values[spec.key] = _render_field(spec, current[spec.key])

        st.markdown("**Logging**")
        for spec in log_specs:
            values[spec.key] = _render_field(spec, current[spec.key])

        submitted = st.form_submit_button("Save settings", type="primary")

    if submitted:
        try:
            path = save_config(build_updates(values))
            st.cache_data.clear()
            st.cache_resource.clear()
            st.success(f"Settings saved to `{path.name}`. Values refresh on the next interaction.")
            st.rerun()
        except Exception as exc:  # noqa: BLE001 - report any write failure to the user
            st.error(f"Could not save settings: {exc}")

    ui.section("Configuration source")
    st.caption(
        "Precedence: environment variables > `config/nova.ini` > built-in defaults. "
        "This page writes `config/nova.ini`; environment variables always win."
    )
    st.code(str(CONFIG_PATH), language="text")
    if not CONFIG_PATH.exists():
        st.caption("`config/nova.ini` does not exist yet — it will be created from the example on save.")

    ui.section("Data & cleanup")
    st.caption(
        "Clear stored data when the database grows too large. Tick exactly what you "
        "want to remove; nothing is deleted until you confirm and press the button."
    )
    targets = st.multiselect(
        "What to clear",
        options=[
            "Jobs",
            "Email history",
            "Application history",
            "Notifications",
            "Approval requests",
            "WhatsApp messages",
        ],
        default=[],
        key="cleanup_targets",
        help="Jobs also clears their pending approval requests.",
    )
    if ui.danger_zone(
        "Delete selected data",
        "This permanently removes the selected records from the local SQLite "
        "database. Export a backup first if you might need the history later.",
        button_label="🗑 Delete selected data",
        key="settings_cleanup",
    ):
        if not targets:
            st.warning("Select at least one item to clear.")
        else:
            removed: list[str] = []
            if "Jobs" in targets:
                removed.append(f"{data.jobs_repository.clear_jobs():,} job(s)")
                data.approvals_repository.clear()
            if "Email history" in targets:
                removed.append(f"{data.history_repository.clear():,} email row(s)")
            if "Application history" in targets:
                removed.append(f"{data.applications_repository.clear():,} application(s)")
            if "Notifications" in targets:
                removed.append(f"{data.notifications_repository.clear_all():,} notification(s)")
            if "Approval requests" in targets:
                removed.append(f"{data.approvals_repository.clear():,} approval request(s)")
            if "WhatsApp messages" in targets:
                removed.append(f"{data.whatsapp_repository.clear_messages():,} WhatsApp message(s)")
            st.cache_data.clear()
            st.success("Deleted " + ", ".join(removed) + ".")
            st.rerun()
