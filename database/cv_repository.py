from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from sqlalchemy.orm import Session
from database.models import CvVersion
from config.logging_config import get_logger

logger = get_logger("nova.cv_repository")

class CvRepository:
    """Repository for managing CV versions and active status."""

    def __init__(self, session_factory):
        self.session_factory = session_factory

    def add_cv(self, filename: str, filepath: str, file_size: int = 0, make_active: bool = False) -> CvVersion:
        """Add a new CV version. If make_active is True or it's the first CV, set as active."""
        with self.session_factory() as session:
            existing_count = session.query(CvVersion).count()
            should_activate = make_active or (existing_count == 0)

            if should_activate:
                session.query(CvVersion).update({CvVersion.is_active: False})

            cv = CvVersion(
                filename=filename,
                filepath=filepath,
                file_size=file_size,
                uploaded_at=datetime.utcnow(),
                is_active=should_activate
            )
            session.add(cv)
            session.commit()
            session.refresh(cv)
            return cv

    def get_all(self) -> List[CvVersion]:
        with self.session_factory() as session:
            return session.query(CvVersion).order_by(CvVersion.uploaded_at.desc()).all()

    def get_active(self) -> Optional[CvVersion]:
        with self.session_factory() as session:
            return session.query(CvVersion).filter_by(is_active=True).first()

    def set_active(self, cv_id: int) -> None:
        with self.session_factory() as session:
            session.query(CvVersion).update({CvVersion.is_active: False})
            target = session.get(CvVersion, cv_id)
            if target:
                target.is_active = True
            session.commit()

    def replace_cv(self, cv_id: int, new_filename: str, new_filepath: str, file_size: int = 0) -> Optional[CvVersion]:
        """Replace an existing CV version record with a new file."""
        with self.session_factory() as session:
            target = session.get(CvVersion, cv_id)
            if target:
                target.filename = new_filename
                target.filepath = new_filepath
                target.file_size = file_size
                target.uploaded_at = datetime.utcnow()
                session.commit()
                session.refresh(target)
                return target
            return None

    def delete(self, cv_id: int) -> Optional[str]:
        """Delete a CV version record and return its file path if found."""
        with self.session_factory() as session:
            target = session.get(CvVersion, cv_id)
            if not target:
                return None
            filepath = target.filepath
            was_active = target.is_active
            session.delete(target)
            session.commit()

            # If active was deleted, promote another CV if available
            if was_active:
                remaining = session.query(CvVersion).order_by(CvVersion.uploaded_at.desc()).first()
                if remaining:
                    remaining.is_active = True
                    session.commit()

            return filepath
