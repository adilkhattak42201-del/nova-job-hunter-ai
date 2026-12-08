"""Tests for the lightweight SQLite schema migration of the ``jobs`` table."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from database.session import _ADDED_JOB_COLUMNS, _migrate_jobs_columns

# The minimum columns a Milestone 1/2 database would have had.
_LEGACY_JOBS_COLUMNS = [
    "id INTEGER PRIMARY KEY AUTOINCREMENT",
    "job_title VARCHAR(512)",
    "company_name VARCHAR(512)",
    "location VARCHAR(512)",
    "job_url TEXT",
    "source_platform VARCHAR(32)",
    "created_at DATETIME",
]


def _legacy_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with engine.begin() as connection:
        connection.execute(
            text(f"CREATE TABLE jobs ({', '.join(_LEGACY_JOBS_COLUMNS)})")
        )
    return engine


def test_migration_adds_milestone3_columns():
    engine = _legacy_engine()
    before = {column["name"] for column in inspect(engine).get_columns("jobs")}
    assert "match_score" not in before

    _migrate_jobs_columns(engine)

    after = {column["name"] for column in inspect(engine).get_columns("jobs")}
    for name, _ddl in _ADDED_JOB_COLUMNS:
        assert name in after


def test_migration_is_idempotent():
    engine = _legacy_engine()
    _migrate_jobs_columns(engine)
    first = {column["name"] for column in inspect(engine).get_columns("jobs")}

    # Running again must not raise (columns already exist).
    _migrate_jobs_columns(engine)
    second = {column["name"] for column in inspect(engine).get_columns("jobs")}

    assert first == second


def test_migration_preserves_existing_rows():
    engine = _legacy_engine()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO jobs (job_title, company_name, location) "
                "VALUES ('Python Developer', 'TechCorp', 'Karachi, Pakistan')"
            )
        )

    _migrate_jobs_columns(engine)

    with engine.begin() as connection:
        row = connection.execute(
            text("SELECT job_title, match_score FROM jobs")
        ).one()
    assert row.job_title == "Python Developer"
    assert row.match_score is None  # new column defaulted to NULL


def test_migration_skips_missing_table():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    # No ``jobs`` table yet - the migration should be a no-op, not an error.
    _migrate_jobs_columns(engine)
    assert "jobs" not in inspect(engine).get_table_names()
