from __future__ import annotations

import pytest
from database.cv_repository import CvRepository

def test_cv_repository_add_and_active(session_factory):
    repo = CvRepository(session_factory)
    cv1 = repo.add_cv("cv_v1.pdf", "data/cvs/cv_v1.pdf", file_size=1024)

    assert cv1.id is not None
    assert cv1.is_active is True

    cv2 = repo.add_cv("cv_v2.pdf", "data/cvs/cv_v2.pdf", file_size=2048, make_active=True)
    assert cv2.is_active is True

    # Check cv1 is no longer active
    all_cvs = repo.get_all()
    assert len(all_cvs) == 2
    
    active = repo.get_active()
    assert active.id == cv2.id

def test_cv_repository_replace_and_delete(session_factory):
    repo = CvRepository(session_factory)
    cv1 = repo.add_cv("cv_old.pdf", "data/cvs/cv_old.pdf", file_size=500)

    replaced = repo.replace_cv(cv1.id, "cv_new.pdf", "data/cvs/cv_new.pdf", file_size=800)
    assert replaced.filename == "cv_new.pdf"
    assert replaced.file_size == 800

    deleted_path = repo.delete(cv1.id)
    assert deleted_path == "data/cvs/cv_new.pdf"
    assert len(repo.get_all()) == 0


def test_cv_uploaded_at_datetime_formatting():
    from datetime import datetime
    from dashboard.views.profile_view import _format_uploaded_at

    dt = datetime(2026, 12, 4, 15, 30, 45)
    assert _format_uploaded_at(dt) == "2026-12-04 15:30:45"
    assert _format_uploaded_at(None) == "Unknown"
    assert _format_uploaded_at("2026-12-04 15:30:45.123456") == "2026-12-04 15:30:45"
    assert _format_uploaded_at("short") == "short"
