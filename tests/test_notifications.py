from __future__ import annotations

import pytest
from database.notifications import NotificationRepository

def test_notification_repository_add_and_get(session_factory):
    repo = NotificationRepository(session_factory)
    notif = repo.add(
        title="CV Processing Complete",
        description="Your CV has been parsed successfully.",
        category="cv",
        related_item_id="cv_1"
    )

    assert notif.id is not None
    assert notif.title == "CV Processing Complete"
    assert notif.is_read is False

    all_notifs = repo.get_all()
    assert len(all_notifs) == 1
    assert all_notifs[0].category == "cv"

def test_notification_duplicate_prevention(session_factory):
    repo = NotificationRepository(session_factory)
    notif1 = repo.add(
        title="GitHub Syncing",
        description="Syncing...",
        category="github",
        related_item_id="git_1"
    )
    notif2 = repo.add(
        title="GitHub Sync Complete",
        description="Finished syncing.",
        category="github",
        related_item_id="git_1"
    )

    all_notifs = repo.get_all()
    # Should update existing unread rather than create a duplicate
    assert len(all_notifs) == 1
    assert all_notifs[0].title == "GitHub Sync Complete"

def test_notification_mark_as_read(session_factory):
    repo = NotificationRepository(session_factory)
    notif = repo.add(
        title="Internship Found",
        description="AI Intern at OpenAI",
        category="internship",
        related_item_id="job_123"
    )

    assert notif.is_read is False
    repo.mark_as_read(notif.id)

    all_notifs = repo.get_all()
    assert all_notifs[0].is_read is True
