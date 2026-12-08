"""Tests for the Gmail client (authentication flow and message fetching).

All network calls are mocked - no real Gmail account is required.
"""

import base64
from email.message import EmailMessage
from email.utils import formatdate

import pytest

from integrations.gmail_client import GmailAuthError, GmailClient, parse_raw_email


def _build_raw(
    subject: str = "Your job alert",
    sender: str = "jobs-listings@linkedin.com",
    message_id: str = "<abc@example.com>",
) -> bytes:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = "me@example.com"
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = message_id
    message.set_content("plain body")
    message.add_alternative("<html><body><p>html body</p></body></html>", subtype="html")
    return message.as_bytes()


def test_parse_raw_email_multipart():
    parsed = parse_raw_email(_build_raw())
    assert parsed.subject == "Your job alert"
    assert "linkedin.com" in parsed.sender
    assert parsed.message_id == "abc@example.com"
    assert "plain body" in (parsed.text_body or "")
    assert "html body" in (parsed.html_body or "")
    assert parsed.date is not None


class _FakeRequest:
    def __init__(self, data):
        self._data = data

    def execute(self):
        return self._data


class _FakeService:
    """Minimal stand-in for the Gmail API service object."""

    def __init__(self, pages=None, raw_by_id=None):
        self._pages = pages or {}
        self._raw_by_id = raw_by_id or {}

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **kwargs):
        return _FakeRequest(self._pages.get(kwargs.get("pageToken"), {}))

    def get(self, **kwargs):
        return _FakeRequest(self._raw_by_id[kwargs["id"]])


def test_list_message_ids_paginates():
    service = _FakeService(
        pages={
            None: {"messages": [{"id": "m1"}, {"id": "m2"}], "nextPageToken": "P2"},
            "P2": {"messages": [{"id": "m3"}]},
        }
    )
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)
    assert client.list_message_ids("query", max_results=10) == ["m1", "m2", "m3"]


def test_list_message_ids_respects_max_results():
    service = _FakeService(pages={None: {"messages": [{"id": "m1"}, {"id": "m2"}, {"id": "m3"}]}})
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)
    assert client.list_message_ids("query", max_results=2) == ["m1", "m2"]


def test_get_email_decodes_raw_content():
    raw_b64 = base64.urlsafe_b64encode(_build_raw()).decode("ascii")
    service = _FakeService(raw_by_id={"m1": {"raw": raw_b64, "threadId": "t1"}})
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)

    parsed = client.get_email("m1")
    assert parsed.message_id == "m1"
    assert parsed.thread_id == "t1"
    assert "html body" in (parsed.html_body or "")


def test_fetch_job_emails_returns_parsed_messages():
    raw_b64 = base64.urlsafe_b64encode(_build_raw()).decode("ascii")
    service = _FakeService(
        pages={None: {"messages": [{"id": "m1"}]}},
        raw_by_id={"m1": {"raw": raw_b64, "threadId": "t1"}},
    )
    client = GmailClient("creds.json", "token.json", ("scope",), service=service)

    emails = client.fetch_job_emails("query", max_results=5)
    assert len(emails) == 1
    assert emails[0].subject == "Your job alert"


def test_missing_credentials_raises(tmp_path):
    client = GmailClient(tmp_path / "missing.json", tmp_path / "token.json", ("scope",))
    with pytest.raises(GmailAuthError):
        client._load_credentials()


def test_auth_flow_saves_token(tmp_path, monkeypatch):
    credentials_file = tmp_path / "credentials.json"
    credentials_file.write_text("{}", encoding="utf-8")
    token_file = tmp_path / "token.json"

    class _FakeCredentials:
        def to_json(self):
            return '{"token": "fake-token", "refresh_token": "r", "client_id": "c"}'

    class _FakeFlow:
        @classmethod
        def from_client_secrets_file(cls, path, scopes):
            return cls()

        def run_local_server(self, port=0):
            return _FakeCredentials()

    monkeypatch.setattr("integrations.gmail_client.InstalledAppFlow", _FakeFlow)
    monkeypatch.setattr("integrations.gmail_client.build", lambda *args, **kwargs: "FAKE_SERVICE")

    client = GmailClient(credentials_file, token_file, ("scope",))
    service = client.authenticate()

    assert service == "FAKE_SERVICE"
    assert token_file.exists()
    assert "fake-token" in token_file.read_text(encoding="utf-8")
