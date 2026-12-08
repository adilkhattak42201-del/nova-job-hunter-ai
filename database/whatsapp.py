"""Persistence for WhatsApp groups and imported messages (v5).

WhatsApp does not offer an official API for reading personal group chats.
NOVA therefore stores the group invite links the user adds and parses the chat
text the user exports / pastes (or drops into the configured inbox folder).
Nothing is uploaded and no account credentials are stored.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from database.models import WhatsAppGroup, WhatsAppMessage, utcnow


class WhatsAppRepository:
    """Data-access object for WhatsApp groups and imported messages."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    # ------------------------------------------------------------------ #
    # Groups
    # ------------------------------------------------------------------ #
    def add_group(
        self, name: str, invite_link: str, *, auto_apply: bool = True
    ) -> WhatsAppGroup:
        """Add a group link (or return the existing row for that link)."""
        name = (name or "").strip() or "WhatsApp group"
        link = (invite_link or "").strip()
        with self._session_factory() as session:
            existing = session.scalars(
                select(WhatsAppGroup).where(WhatsAppGroup.invite_link == link)
            ).first()
            if existing is not None:
                existing.name = name
                existing.auto_apply = bool(auto_apply)
                session.commit()
                session.refresh(existing)
                return existing

            row = WhatsAppGroup(
                name=name,
                invite_link=link,
                enabled=True,
                auto_apply=bool(auto_apply),
                created_at=utcnow(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def list_groups(self, *, only_enabled: bool = False) -> list[WhatsAppGroup]:
        with self._session_factory() as session:
            stmt = select(WhatsAppGroup).order_by(WhatsAppGroup.created_at.asc())
            if only_enabled:
                stmt = stmt.where(WhatsAppGroup.enabled.is_(True))
            return list(session.scalars(stmt))

    def get_group(self, group_id: int) -> WhatsAppGroup | None:
        with self._session_factory() as session:
            return session.get(WhatsAppGroup, group_id)

    def set_enabled(self, group_id: int, enabled: bool) -> None:
        with self._session_factory() as session:
            row = session.get(WhatsAppGroup, group_id)
            if row is not None:
                row.enabled = bool(enabled)
                session.commit()

    def set_auto_apply(self, group_id: int, auto_apply: bool) -> None:
        with self._session_factory() as session:
            row = session.get(WhatsAppGroup, group_id)
            if row is not None:
                row.auto_apply = bool(auto_apply)
                session.commit()

    def delete_group(self, group_id: int) -> None:
        with self._session_factory() as session:
            row = session.get(WhatsAppGroup, group_id)
            if row is not None:
                session.delete(row)
                session.commit()

    def touch_scan(self, group_id: int, *, messages: int = 0, jobs: int = 0) -> None:
        with self._session_factory() as session:
            row = session.get(WhatsAppGroup, group_id)
            if row is None:
                return
            row.last_scan_at = utcnow()
            row.messages_imported = int(row.messages_imported or 0) + messages
            row.jobs_found = int(row.jobs_found or 0) + jobs
            session.commit()

    # ------------------------------------------------------------------ #
    # Messages
    # ------------------------------------------------------------------ #
    def add_message(
        self,
        *,
        group_id: int | None,
        message_text: str,
        sender: str = "",
        received_at=None,
        processed: bool = False,
        jobs_found: int = 0,
    ) -> WhatsAppMessage:
        with self._session_factory() as session:
            row = WhatsAppMessage(
                group_id=group_id,
                sender=(sender or "").strip() or None,
                message_text=message_text or "",
                received_at=received_at,
                processed=bool(processed),
                jobs_found=int(jobs_found or 0),
                created_at=utcnow(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def list_messages(self, limit: int = 100, *, unprocessed_only: bool = False) -> list[WhatsAppMessage]:
        with self._session_factory() as session:
            stmt = select(WhatsAppMessage).order_by(
                WhatsAppMessage.created_at.desc(), WhatsAppMessage.id.desc()
            )
            if unprocessed_only:
                stmt = stmt.where(WhatsAppMessage.processed.is_(False))
            return list(session.scalars(stmt.limit(limit)))

    def mark_processed(self, message_id: int, jobs_found: int) -> None:
        with self._session_factory() as session:
            row = session.get(WhatsAppMessage, message_id)
            if row is not None:
                row.processed = True
                row.jobs_found = int(jobs_found or 0)
                session.commit()

    def delete_message(self, message_id: int) -> bool:
        """Delete one imported WhatsApp message."""
        with self._session_factory() as session:
            deleted = (
                session.query(WhatsAppMessage)
                .filter(WhatsAppMessage.id == message_id)
                .delete(synchronize_session=False)
            )
            session.commit()
            return bool(deleted)

    def clear_messages(self) -> int:
        """Delete every imported WhatsApp message (groups are kept)."""
        with self._session_factory() as session:
            deleted = session.query(WhatsAppMessage).delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)

    def count_messages(self) -> int:
        with self._session_factory() as session:
            return int(session.scalar(select(func.count()).select_from(WhatsAppMessage)) or 0)

    def total_jobs_found(self) -> int:
        with self._session_factory() as session:
            return int(session.scalar(select(func.coalesce(func.sum(WhatsAppMessage.jobs_found), 0))) or 0)
