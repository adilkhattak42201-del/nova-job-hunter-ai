"""Pytest fixtures shared across the NOVA Job Hunter AI test suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.models import RawEmail
from database.applications import ApplicationRepository
from database.history import EmailHistoryRepository
from database.models import Base
from database.repository import JobRepository
from database.session import make_session_factory

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture
def read_fixture():
    """Return a function that reads a fixture file by name."""

    def _read(filename: str) -> str:
        return (FIXTURES_DIR / filename).read_text(encoding="utf-8")

    return _read


@pytest.fixture
def session_factory() -> sessionmaker:
    """A session factory backed by an in-memory SQLite database."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    return make_session_factory(engine)


@pytest.fixture
def repository(session_factory) -> JobRepository:
    """A job repository backed by an in-memory SQLite database."""
    return JobRepository(session_factory)


@pytest.fixture
def history_repository(session_factory) -> EmailHistoryRepository:
    """An email-history repository sharing the same in-memory database."""
    return EmailHistoryRepository(session_factory)


@pytest.fixture
def application_repository(session_factory) -> ApplicationRepository:
    """An application repository sharing the same in-memory database."""
    return ApplicationRepository(session_factory)


@pytest.fixture
def make_email():
    """Factory building :class:`RawEmail` objects for tests."""

    def _make(
        *,
        subject: str = "Job alert",
        sender: str = "jobs-listings@linkedin.com",
        html: str | None = None,
        text: str | None = None,
        message_id: str = "msg-1",
        thread_id: str = "thread-1",
        date=None,
    ) -> RawEmail:
        return RawEmail(
            message_id=message_id,
            subject=subject,
            sender=sender,
            date=date,
            thread_id=thread_id,
            html_body=html,
            text_body=text,
        )

    return _make
