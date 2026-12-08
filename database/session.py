"""SQLAlchemy engine, session factory and schema initialisation helpers."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from config.logging_config import get_logger
from config.settings import get_settings
from database.models import Base

# Columns added after the initial (Milestone 1/2) schema. Applied to existing
# SQLite databases via ``ALTER TABLE`` so upgrades keep the collected data.
_ADDED_JOB_COLUMNS: tuple[tuple[str, str], ...] = (
    ("job_category", "VARCHAR(64)"),
    ("is_remote", "BOOLEAN NOT NULL DEFAULT 0"),
    ("match_score", "FLOAT"),
    ("match_rationale", "TEXT"),
    ("discovery_source", "VARCHAR(64)"),
    ("audience", "VARCHAR(16) NOT NULL DEFAULT 'self'"),
    ("published_at", "DATETIME"),
    ("date_verified", "BOOLEAN NOT NULL DEFAULT 0"),
    ("is_deleted", "BOOLEAN NOT NULL DEFAULT 0"),
    ("deleted_at", "DATETIME"),
)

_ADDED_APPLICATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("response_status", "VARCHAR(20) NOT NULL DEFAULT 'none'"),
    ("response_at", "DATETIME"),
    ("response_snippet", "TEXT"),
)


def create_db_engine(database_url: str | None = None, echo: bool = False) -> Engine:
    """Create a SQLAlchemy engine (SQLite by default)."""
    url = database_url or get_settings().resolved_database_url
    connect_args: dict = {}
    if url.startswith("sqlite"):
        # Allow the connection to be reused across threads (Gmail client + main).
        connect_args["check_same_thread"] = False
    return create_engine(url, echo=echo, future=True, connect_args=connect_args)


def init_db(engine: Engine) -> None:
    """Create all tables if they do not exist yet, then apply small migrations."""
    Base.metadata.create_all(engine)
    _migrate_jobs_columns(engine)
    _migrate_application_columns(engine)
    _migrate_notifications_table(engine)
    _migrate_cv_versions_table(engine)


def _migrate_notifications_table(engine: Engine) -> None:
    """Ensure notifications table exists in existing SQLite databases."""
    if engine.dialect.name != "sqlite":
        return
    inspector = inspect(engine)
    if "notifications" not in inspector.get_table_names():
        logger = get_logger("nova.db")
        with engine.begin() as connection:
            connection.execute(text("""
                CREATE TABLE notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME NOT NULL,
                    title VARCHAR(255) NOT NULL,
                    description TEXT NOT NULL,
                    category VARCHAR(64) NOT NULL DEFAULT 'general',
                    related_item_id VARCHAR(128),
                    is_read BOOLEAN NOT NULL DEFAULT 0,
                    created_at DATETIME NOT NULL
                )
            """))
            logger.info("Created notifications table successfully.")


def _migrate_cv_versions_table(engine: Engine) -> None:
    """Ensure cv_versions table exists in existing SQLite databases."""
    if engine.dialect.name != "sqlite":
        return
    inspector = inspect(engine)
    if "cv_versions" not in inspector.get_table_names():
        logger = get_logger("nova.db")
        with engine.begin() as connection:
            connection.execute(text("""
                CREATE TABLE cv_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename VARCHAR(255) NOT NULL,
                    filepath TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    uploaded_at DATETIME NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT 0
                )
            """))
            logger.info("Created cv_versions table successfully.")




def _migrate_jobs_columns(engine: Engine) -> None:
    """Add Milestone 3 columns to a pre-existing ``jobs`` table (SQLite).

    ``Base.metadata.create_all`` only creates *missing tables* - it never alters
    an existing one. This keeps old databases compatible without losing data.
    """
    if engine.dialect.name != "sqlite":
        return

    inspector = inspect(engine)
    if "jobs" not in inspector.get_table_names():
        return

    existing = {column["name"] for column in inspector.get_columns("jobs")}
    missing = [(name, ddl) for name, ddl in _ADDED_JOB_COLUMNS if name not in existing]
    if not missing:
        return

    logger = get_logger("nova.db")
    with engine.begin() as connection:
        for name, ddl in missing:
            connection.execute(text(f"ALTER TABLE jobs ADD COLUMN {name} {ddl}"))
            logger.info("Migrated jobs table: added column '%s'.", name)


def _migrate_application_columns(engine: Engine) -> None:
    """Add response-tracking columns to a pre-existing ``applications`` table."""
    if engine.dialect.name != "sqlite":
        return

    inspector = inspect(engine)
    if "applications" not in inspector.get_table_names():
        return

    existing = {column["name"] for column in inspector.get_columns("applications")}
    missing = [
        (name, ddl)
        for name, ddl in _ADDED_APPLICATION_COLUMNS
        if name not in existing
    ]
    if not missing:
        return

    logger = get_logger("nova.db")
    with engine.begin() as connection:
        for name, ddl in missing:
            connection.execute(text(f"ALTER TABLE applications ADD COLUMN {name} {ddl}"))
            logger.info("Migrated applications table: added column '%s'.", name)


def make_session_factory(engine: Engine) -> sessionmaker:
    """Return a configured session factory bound to ``engine``."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
