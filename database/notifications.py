from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from sqlalchemy.orm import Session
from database.models import Notification
from config.logging_config import get_logger

logger = get_logger("nova.notifications")

class NotificationRepository:
    """Repository for creating, listing and managing notifications."""

    def __init__(self, session_factory):
        self.session_factory = session_factory

    def add(
        self,
        title: str,
        description: str,
        category: str = "general",
        related_item_id: Optional[str] = None,
    ) -> Notification:
        """Create and persist a new notification, preventing duplicate unread entries for the same related item."""
        with self.session_factory() as session:
            if related_item_id:
                existing = session.query(Notification).filter_by(
                    category=category,
                    related_item_id=str(related_item_id),
                    is_read=False
                ).first()
                if existing:
                    existing.title = title
                    existing.description = description
                    existing.timestamp = datetime.utcnow()
                    session.commit()
                    session.refresh(existing)
                    return existing

            notif = Notification(
                timestamp=datetime.utcnow(),
                title=title,
                description=description,
                category=category,
                related_item_id=str(related_item_id) if related_item_id else None,
                is_read=False,
                created_at=datetime.utcnow()
            )
            session.add(notif)
            session.commit()
            session.refresh(notif)
            return notif

    def get_all(self, limit: int = 100) -> List[Notification]:
        with self.session_factory() as session:
            return session.query(Notification).order_by(Notification.timestamp.desc()).limit(limit).all()

    def mark_as_read(self, notification_id: int) -> None:
        with self.session_factory() as session:
            notif = session.get(Notification, notification_id)
            if notif:
                notif.is_read = True
                session.commit()

    def mark_all_as_read(self) -> None:
        with self.session_factory() as session:
            session.query(Notification).filter_by(is_read=False).update({Notification.is_read: True})
            session.commit()

    def delete(self, notification_id: int) -> bool:
        """Delete a single notification."""
        with self.session_factory() as session:
            deleted = (
                session.query(Notification)
                .filter(Notification.id == notification_id)
                .delete(synchronize_session=False)
            )
            session.commit()
            return bool(deleted)

    def clear_all(self) -> int:
        """Delete every notification. Returns the number of rows removed."""
        with self.session_factory() as session:
            deleted = session.query(Notification).delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)

    def clear_stale(self, *, keep_today_local: bool = True) -> int:
        """Delete old/stale notifications (keeps today's local notifications by default)."""
        from datetime import datetime, timedelta

        cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        with self.session_factory() as session:
            query = session.query(Notification)
            if keep_today_local:
                query = query.filter(Notification.timestamp < cutoff)
            deleted = query.delete(synchronize_session=False)
            session.commit()
            return int(deleted or 0)

