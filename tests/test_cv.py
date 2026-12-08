"""Tests for CV loading (text + PDF) used by the match scorer."""

from __future__ import annotations

import sys
import types

import pytest

from core.cv import CvError, load_cv_profile, load_cv_text


def test_load_cv_text_from_plain_text(tmp_path):
    path = tmp_path / "cv.txt"
    path.write_text("Adil Khan\nPython, Django, SQL, AWS\n", encoding="utf-8")

    text = load_cv_text(path)
    assert "Adil Khan" in text
    assert "Python" in text


def test_load_cv_profile_extracts_skills_and_word_count(tmp_path):
    path = tmp_path / "cv.md"
    path.write_text(
        "Experience with Python, Django, PostgreSQL, Docker and AWS.",
        encoding="utf-8",
    )

    profile = load_cv_profile(path)
    assert profile.is_empty is False
    assert {"Python", "Django", "PostgreSQL", "Docker", "AWS"}.issubset(set(profile.skills))
    assert profile.word_count > 0


def test_missing_cv_raises_cv_error():
    with pytest.raises(CvError):
        load_cv_text("definitely-missing-cv-12345.pdf")


def test_load_pdf_uses_pdf_reader(tmp_path, monkeypatch):
    class _Page:
        def extract_text(self) -> str:
            return "Python developer"

    class _FakeReader:
        def __init__(self, _path) -> None:
            self.pages = [_Page(), _Page()]

    fake_module = types.ModuleType("pypdf")
    fake_module.PdfReader = _FakeReader
    monkeypatch.setitem(sys.modules, "pypdf", fake_module)

    path = tmp_path / "cv.pdf"
    path.write_bytes(b"%PDF-1.4 not-a-real-pdf")

    text = load_cv_text(path)
    assert text.count("Python developer") == 2
