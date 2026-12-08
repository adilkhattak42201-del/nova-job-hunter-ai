"""Agent Chat page: talk to NOVA about the job hunt (v5)."""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from core.agent_chat import AgentAssistant
from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService


def _assistant() -> AgentAssistant:
    settings = get_settings()
    try:
        from integrations.gemini_client import create_default_gemini_client

        gemini = create_default_gemini_client()
    except Exception:  # noqa: BLE001
        gemini = None
    return AgentAssistant(gemini=gemini, agent_name=settings.agent_name)


def _run_action(action: str | None, data: DashboardData, monitor: MonitoringService) -> str | None:
    """Execute a dashboard action requested by the assistant."""
    if not action:
        return None
    if action == "start_monitoring":
        monitor.start()
        return "Monitoring ON ho gaya."
    if action == "stop_monitoring":
        monitor.stop()
        return "Monitoring OFF ho gaya."
    if action == "run_cycle":
        from dashboard.autopilot import run_cycle

        with st.spinner("Running a complete NOVA cycle…"):
            result = run_cycle(data)
        return (
            f"Cycle complete: {result.get('jobs_saved', 0)} jobs saved, "
            f"{result.get('auto_applied', 0)} auto-applied, "
            f"{result.get('pending_approvals', 0)} pending approvals."
        )
    if action == "check_responses":
        from core.applications import create_default_application_service

        with st.spinner("Checking Gmail replies…"):
            service = create_default_application_service(data.applications_repository)
            found = service.check_responses(
                notifier=lambda app, snippet: data.notifications_repository.add(
                    title="Employer replied",
                    description=f"{app.company_name or 'Company'} replied: {snippet}",
                    category="response",
                    related_item_id=app.id,
                )
            )
        return f"{found} new reply/replies found."
    if action == "refresh":
        st.cache_data.clear()
        return "Data refreshed."
    return None


def _handle_message(text: str, data: DashboardData, monitor: MonitoringService) -> None:
    repo = data.chat_repository
    repo.add("user", text)
    context = data.agent_context(monitor.status())
    reply = _assistant().reply(text, context)
    action_result = _run_action(reply.action, data, monitor)
    message = reply.text
    if action_result:
        message = f"{message}\n\n_{action_result}_"
    repo.add("assistant", message)
    st.session_state["nova_last_reply"] = message
    st.rerun()


def render(data: DashboardData, monitor: MonitoringService) -> None:
    settings = get_settings()
    ui.hero(
        "Agent Chat",
        f"Talk to {settings.agent_name} — ask what it is doing, which jobs matched, or start / stop monitoring.",
        "CHAT",
    )

    # --- Quick commands ---
    st.caption("Quick commands")
    quick = st.columns(5)
    commands = [
        ("Aaj kitni jobs aayi?", "aaj kitni jobs aayi?"),
        ("80%+ jobs?", "kitni jobs 80% se upar mili?"),
        ("70 wali pending?", "70 wali kaun si jobs pending hain?"),
        ("Kahan apply kiya?", "kis company mein apply kiya?"),
        ("Monitoring ON karo", "monitoring on karo"),
    ]
    for column, (label, command) in zip(quick, commands):
        with column:
            if st.button(label, use_container_width=True, key=f"quick_{command}"):
                _handle_message(command, data, monitor)

    ui.section("Conversation")
    messages = data.chat_repository.list_recent(limit=60)
    if not messages:
        st.info(
            "Assalam o Alaikum sir! Main NOVA hoon. Poochhein *aaj kitni jobs aayi?*, "
            "*kitni jobs 80% se upar mili?*, *70 wali kaun si jobs pending hain?* "
            "ya likhein *monitoring on karo*."
        )
    for message in messages:
        role = "assistant" if message.role == "assistant" else "user"
        with st.chat_message(role):
            st.markdown(message.message)

    if messages:
        spoken = st.session_state.get("nova_last_reply") or next(
            (m.message for m in reversed(messages) if m.role == "assistant"), ""
        )
        controls = st.columns([1, 1, 2])
        with controls[0]:
            if st.button("🔊 Speak Reply", use_container_width=True):
                ui.speak(
                    spoken.replace("**", "").replace("_", "").replace("`", ""),
                    key="chat_speak_reply",
                )
        with controls[1]:
            if st.button("🗑 Clear conversation", use_container_width=True):
                data.chat_repository.clear()
                st.session_state.pop("nova_last_reply", None)
                st.rerun()

    prompt = st.chat_input("NOVA se poochhein…")
    if prompt:
        _handle_message(prompt, data, monitor)

    with st.expander("What can NOVA do?", expanded=False):
        st.markdown(
            "- **Monitoring ON/OFF** — start or pause the full autopilot.\n"
            "- **Today's jobs** — how many new jobs were found today.\n"
            "- **80%+ jobs** — which strong matches were applied to automatically.\n"
            "- **70–79% pending** — exact companies, titles and scores waiting for review.\n"
            "- **Applications** — company, role, recipient, status and timestamp.\n"
            "- **Email history** — which alert emails were processed.\n"
            "- **Responses** — check Gmail threads for employer replies.\n"
            "- **Run now** — one complete cycle immediately.\n"
            "- **Speak Reply** — read NOVA's answer aloud in the browser."
        )
