"""WhatsApp Groups page: links, chat import, scanning and job extraction (v5)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import streamlit as st

from config.settings import get_settings
from core.whatsapp_parser import build_share_text
from core.whatsapp_service import WhatsAppService
from dashboard import components as ui
from dashboard.data import DashboardData
from dashboard.monitor import MonitoringService


def _service(data: DashboardData) -> WhatsAppService:
    return WhatsAppService(data.jobs_repository, data.whatsapp_repository)


def _auto_apply(data: DashboardData, job_ids: list[int]) -> str:
    if not job_ids:
        return ""
    from dashboard.autopilot import build_auto_apply

    result = build_auto_apply(data).process(job_ids, audience="self", allow_auto=True)
    return (
        f"Auto-apply: {result.auto_applied} sent, "
        f"{result.pending_approvals} pending approval."
    )


def _render_add_group(data: DashboardData) -> None:
    ui.section("Add a WhatsApp group")
    with st.form("whatsapp_add_group"):
        name = st.text_input("Group name", placeholder="e.g. Karachi IT Jobs")
        link = st.text_input(
            "Group invite link",
            placeholder="https://chat.whatsapp.com/…",
            help="Paste the group invite link. It is stored locally only.",
        )
        auto_apply = st.toggle(
            "Auto-apply jobs from this group (80%+ match)",
            value=True,
            help="When ON, matching jobs with an application email are emailed automatically.",
        )
        submitted = st.form_submit_button("➕ Add group", type="primary")
    if submitted:
        if not name.strip() or not link.strip():
            st.error("Group name and invite link are both required.")
            return
        if not link.strip().lower().startswith(("http://", "https://")):
            st.error("That does not look like a link. It should start with https://")
            return
        group = data.whatsapp_repository.add_group(name, link, auto_apply=auto_apply)
        st.success(f"Saved group **{group.name}**.")
        st.rerun()


def _render_groups(data: DashboardData) -> None:
    ui.section("Your groups")
    groups = data.whatsapp_repository.list_groups()
    if not groups:
        st.info("No groups yet. Add your first group link above.")
        return

    for group in groups:
        with st.container():
            left, middle, right = st.columns([2.6, 1.4, 1])
            with left:
                st.markdown(f"**{group.name}**")
                st.caption(group.invite_link)
                st.caption(
                    f"Messages imported: {group.messages_imported} · "
                    f"Jobs found: {group.jobs_found} · "
                    f"Last scan: {str(group.last_scan_at)[:19] if group.last_scan_at else '—'}"
                )
            with middle:
                enabled = st.toggle(
                    "Enabled", value=bool(group.enabled), key=f"wa_enabled_{group.id}"
                )
                if enabled != bool(group.enabled):
                    data.whatsapp_repository.set_enabled(group.id, enabled)
                    st.rerun()
                auto = st.toggle(
                    "Auto-apply", value=bool(group.auto_apply), key=f"wa_auto_{group.id}"
                )
                if auto != bool(group.auto_apply):
                    data.whatsapp_repository.set_auto_apply(group.id, auto)
                    st.rerun()
            with right:
                if st.button("🗑 Delete", key=f"wa_delete_{group.id}", use_container_width=True):
                    data.whatsapp_repository.delete_group(group.id)
                    st.rerun()
            st.divider()


def _render_import(data: DashboardData) -> None:
    settings = get_settings()
    groups = data.whatsapp_repository.list_groups()
    ui.section("Import / paste chat text")
    st.caption(
        "WhatsApp does not allow apps to read personal group chats automatically. "
        "Export the group chat from WhatsApp (Chat → More → Export chat → Without media) "
        "or copy the messages and paste them below. NOVA parses them locally."
    )

    group_options = {group.id: group.name for group in groups}
    group_id = st.selectbox(
        "Which group is this chat from?",
        options=[None, *group_options.keys()],
        format_func=lambda value: "Unassigned / other" if value is None else group_options[value],
        key="wa_import_group",
    )

    pasted = st.text_area(
        "Paste chat messages",
        height=220,
        placeholder="[12/04/26, 3:45 PM] Ali: Hiring Python Developer at XYZ, Karachi. Send CV to hr@xyz.com",
        key="wa_paste",
    )
    uploaded = st.file_uploader("…or upload a WhatsApp .txt export", type=["txt"], key="wa_upload")

    left, right = st.columns(2)
    with left:
        if st.button("📥 Import pasted text", type="primary", use_container_width=True):
            if not pasted.strip():
                st.warning("Paste some chat text first.")
            else:
                result = _service(data).import_text(pasted, group_id=group_id)
                st.success(
                    f"{result.jobs_found} job(s) found, {result.jobs_saved} new saved, "
                    f"{result.duplicates} duplicate(s)."
                )
                note = _auto_apply(data, result.saved_job_ids)
                if note:
                    st.info(note)
                st.rerun()
    with right:
        if uploaded is not None:
            text = uploaded.getvalue().decode("utf-8", errors="replace")
            if st.button("📥 Import uploaded file", use_container_width=True):
                result = _service(data).import_text(text, group_id=group_id)
                st.success(
                    f"{result.jobs_found} job(s) found, {result.jobs_saved} new saved."
                )
                note = _auto_apply(data, result.saved_job_ids)
                if note:
                    st.info(note)
                st.rerun()

    ui.section("Inbox folder")
    st.caption(
        f"Drop WhatsApp .txt exports into `{settings.whatsapp_inbox_dir}` and press scan. "
        "Processed files are moved to the `processed` sub-folder."
    )
    inbox = Path(settings.whatsapp_inbox_dir)
    files = sorted(inbox.glob("*.txt")) if inbox.exists() else []
    st.caption(f"{len(files)} file(s) waiting in the inbox.")
    if st.button("🔄 Scan inbox now", use_container_width=False):
        result = _service(data).scan_inbox()
        st.success(
            f"Inbox scan: {result.jobs_found} job(s) found, {result.jobs_saved} new saved."
        )
        note = _auto_apply(data, result.saved_job_ids)
        if note:
            st.info(note)
        st.rerun()


def _render_recent(data: DashboardData) -> None:
    ui.section("Recently imported messages")
    messages = data.whatsapp_repository.list_messages(limit=15)
    if not messages:
        st.caption("No messages imported yet.")
        return
    for message in messages:
        with st.expander(
            f"#{message.id} · {str(message.created_at)[:19]} · {message.jobs_found} job(s)"
        ):
            st.text(message.message_text[:2000])
            st.caption(
                f"Group: {message.group_id or '—'} · Processed: {message.processed}"
            )
            if st.button("🗑 Delete this message", key=f"wa_del_msg_{message.id}"):
                data.whatsapp_repository.delete_message(message.id)
                st.rerun()

    ui.section("Clean up")
    total_messages = data.whatsapp_repository.count_messages()
    if ui.danger_zone(
        "Clear imported WhatsApp messages",
        f"This deletes {total_messages:,} imported chat message(s). Group links are "
        "kept and stored jobs are not affected.",
        button_label="🗑 Clear WhatsApp messages",
        key="wa_clear_messages",
    ):
        deleted = data.whatsapp_repository.clear_messages()
        st.cache_data.clear()
        st.success(f"Deleted {deleted:,} imported message(s).")
        st.rerun()

    # Shareable job details (useful for forwarding to the group).
    jobs = data.jobs_dataframe(limit=200)
    if not jobs.empty and "Platform" in jobs:
        whatsapp_jobs = jobs[jobs["Platform"] == "WhatsApp"].head(10)
        if not whatsapp_jobs.empty:
            ui.section("WhatsApp jobs — shareable text")
            for _, row in whatsapp_jobs.iterrows():
                text = build_share_text(row)
                with st.expander(f"{row['Title'] or 'Untitled'} — {row['Company'] or 'Unknown'}"):
                    st.code(text, language="text")
                    st.link_button(
                        "Share on WhatsApp",
                        "https://wa.me/?text=" + quote(text, safe=""),
                    )


def render(data: DashboardData, monitor: MonitoringService | None = None) -> None:
    ui.hero(
        "WhatsApp Groups",
        "Add multiple group links, import job posts and auto-apply 80%+ matches.",
        "WHATSAPP",
    )
    st.info(
        "**Privacy:** group links and chat exports stay in your local database. "
        "NOVA never logs into WhatsApp and never uploads your contacts or messages."
    )
    _render_add_group(data)
    _render_groups(data)
    _render_import(data)
    _render_recent(data)
