"""Persistence for the in-app NOVA assistant conversation (v5)."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from database.models import AgentChatMessage, utcnow


class ChatRepository:
    """Stores user / assistant chat messages so the conversation survives reloads."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    def add(self, role: str, message: str) -> AgentChatMessage:
        with self._session_factory() as session:
            row = AgentChatMessage(
                role=(role or "user").strip().lower(),
                message=message or "",
                created_at=utcnow(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def list_recent(self, limit: int = 50) -> list[AgentChatMessage]:
        with self._session_factory() as session:
            stmt = (
                select(AgentChatMessage)
                .order_by(AgentChatMessage.created_at.desc(), AgentChatMessage.id.desc())
                .limit(limit)
            )
            return list(reversed(list(session.scalars(stmt))))

    def clear(self) -> None:
        with self._session_factory() as session:
            session.execute(delete(AgentChatMessage))
            session.commit()
