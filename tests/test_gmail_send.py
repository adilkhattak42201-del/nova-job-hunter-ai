"""Tests for Gmail sending (MIME building + send_message). Network is mocked."""

from __future__ import annotations

import base64

import httplib2
import pytest
from googleapiclient.errors import HttpError

from integrations.gmail_client import (
    EmailAttachment,
    GmailClient,
    GmailSendError,
    build_mime_message,
)


class _FakeRequest:
    def __init__(self, payload=None, error=None):
        self._payload = payload
        self._error = error

    def execute(self):
        if self._error is not None:
            raise self._error
        return self._payload


class _FakeSendService:
    """Minimal Gmail service stand-in exposing messages().send()."""

    def __init__(self, payload=None, error=None):
        self._payload = payload or {"id": "msg-1", "threadId": "thr-1", "labelIds": ["SENT"]}
        self._error = error
        self.calls: list[dict] = []

    def users(self):
        return self

    def messages(self):
        return self

    def send(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeRequest(self._payload, self._error)


def test_build_mime_message_has_headers_body_and_attachment():
    attachment = EmailAttachment("cv.pdf", b"%PDF-1.4 fake", "application/pdf")
    message = build_mime_message(
        to="hr@example.com",
        subject="Application",
        body="Hello there",
        cc="cc@example.com",
        attachments=[attachment],
    )

    assert message["To"] == "hr@example.com"
    assert message["Cc"] == "cc@example.com"
    assert message["Subject"] == "Application"
    assert "Hello there" in message.get_body(preferencelist=("plain",)).get_content()

    attachments = list(message.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "cv.pdf"
    assert attachments[0].get_payload(decode=True) == b"%PDF-1.4 fake"


def test_build_mime_message_without_attachments_is_plain_text():
    message = build_mime_message(to="hr@example.com", subject="Hi", body="Body only")
    assert message["To"] == "hr@example.com"
    assert list(message.iter_attachments()) == []


def test_send_message_returns_ids_and_posts_base64_raw():
    service = _FakeSendService()
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)

    result = client.send_message(to="hr@example.com", subject="Hi", body="Body")

    assert result == {"id": "msg-1", "threadId": "thr-1", "labelIds": ["SENT"]}
    call = service.calls[0]
    assert call["userId"] == "me"
    raw = call["body"]["raw"]
    decoded = base64.urlsafe_b64decode(raw.encode("ascii"))
    assert b"To: hr@example.com" in decoded
    assert b"Body" in decoded


def test_send_message_attaches_cv_bytes():
    service = _FakeSendService()
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)
    attachment = EmailAttachment("adil_cv.pdf", b"%PDF-1.4 real cv", "application/pdf")

    client.send_message(
        to="hr@example.com", subject="Hi", body="Body", attachments=[attachment]
    )

    raw = base64.urlsafe_b64decode(service.calls[0]["body"]["raw"].encode("ascii"))
    assert b"adil_cv.pdf" in raw


def test_send_message_wraps_http_error_in_send_error():
    http_error = HttpError(httplib2.Response({"status": 403}), b'{"error": "forbidden"}')
    service = _FakeSendService(error=http_error)
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)

    with pytest.raises(GmailSendError):
        client.send_message(to="hr@example.com", subject="Hi", body="Body")
