"""Database package: SQLAlchemy models, session factory and repositories."""

from database.applications import ApplicationRecord, ApplicationRepository
from database.history import EmailHistoryRepository, EmailMeta
from database.models import Application, Base, Job, ProcessedEmail, SyncState
from database.repository import BatchSummary, JobRepository, SaveResult
from database.session import create_db_engine, init_db, make_session_factory

__all__ = [
    "Base",
    "Job",
    "ProcessedEmail",
    "SyncState",
    "Application",
    "JobRepository",
    "SaveResult",
    "BatchSummary",
    "EmailHistoryRepository",
    "EmailMeta",
    "ApplicationRepository",
    "ApplicationRecord",
    "create_db_engine",
    "init_db",
    "make_session_factory",
]
