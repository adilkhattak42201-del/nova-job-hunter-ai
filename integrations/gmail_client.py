"""Gmail API client (official, OAuth 2.0, read-only).

Security notes
--------------
* Credentials are never hardcoded - the OAuth client secret and token are read
  from file paths supplied by configuration.
* The minimum scope ``gmail.readonly`` is requested.
* The token file should be stored outside version control (see ``.gitignore``).
* Message bodies are returned as *untrusted* strings; nothing is executed.

Reliability notes
-----------------
* Transient API/network failures (HTTP 429/5xx, socket errors) are retried with
  exponential backoff via :func:`core.retry.retry_call`.
* Large result sets are fetched page-by-page (``nextPageToken``).
"""

from __future__ import annotations

import base64
import email
import time
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config.logging_config import get_logger
from config.settings import get_settings
from core.models import RawEmail
from core.retry import retry_call

# Gmail caps a single list page at 500 messages.
_MAX_PAGE_SIZE = 500


class GmailAuthError(RuntimeError):
    """Raised when Gmail authentication cannot be completed."""


class GmailSendError(RuntimeError):
    """Raised when a message could not be sent through the Gmail API."""


@dataclass
class EmailAttachment:
    """A single file attachment (data held in memory, never a path)."""

    filename: str
    data: bytes
    mimetype: str = "application/octet-stream"


def parse_raw_email(raw_bytes: bytes) -> RawEmail:
    """Parse raw RFC-822 bytes into a :class:`RawEmail` (untrusted content)."""
    message = email.message_from_bytes(raw_bytes, policy=policy.default)

    subject = str(message.get("Subject", "") or "")
    sender = str(message.get("From", "") or "")
    date_header = message.get("Date")
    date = None
    if date_header:
        try:
            date = parsedate_to_datetime(str(date_header))
        except (TypeError, ValueError):
            date = None

    text_parts: list[str] = []
    html_parts: list[str] = []

    if message.is_multipart():
        for part in message.walk():
            if part.get_content_disposition() == "attachment":
                continue
            content_type = part.get_content_type()
            if content_type not in ("text/plain", "text/html"):
                continue
            try:
                content = part.get_content()
            except (LookupError, ValueError):
                payload = part.get_payload(decode=True) or b""
                content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if content_type == "text/plain":
                text_parts.append(content)
            else:
                html_parts.append(content)
    else:
        try:
            content = message.get_content()
        except (LookupError, ValueError):
            payload = message.get_payload(decode=True) or b""
            content = payload.decode(message.get_content_charset() or "utf-8", errors="replace")
        if message.get_content_type() == "text/html":
            html_parts.append(content)
        else:
            text_parts.append(content)

    return RawEmail(
        message_id=str(message.get("Message-ID", "") or "").strip("<>"),
        subject=subject,
        sender=sender,
        date=date,
        text_body="\n".join(text_parts) if text_parts else None,
        html_body="\n".join(html_parts) if html_parts else None,
    )


class GmailClient:
    """Thin wrapper over the Gmail v1 REST API (read-only)."""

    def __init__(
        self,
        credentials_file: Path,
        token_file: Path,
        scopes: tuple[str, ...],
        service=None,
        *,
        max_retries: int = 3,
        backoff: float = 1.0,
        sleeper=time.sleep,
    ) -> None:
        self._credentials_file = Path(credentials_file)
        self._token_file = Path(token_file)
        self._scopes = list(scopes)
        self._service = service
        self._max_retries = max(1, max_retries)
        self._backoff = backoff
        self._sleeper = sleeper
        self._logger = get_logger("nova.gmail")

    # ------------------------------------------------------------------ #
    # Authentication
    # ------------------------------------------------------------------ #
    @property
    def service(self):
        """Return the Gmail service, authenticating on first use."""
        if self._service is None:
            self._service = self._build_service()
        return self._service

    def _build_service(self):
        credentials = self._load_credentials()
        return build("gmail", "v1", credentials=credentials, cache_discovery=False)

    def _load_credentials(self) -> Credentials:
        credentials = None
        if self._token_file.exists():
            credentials = Credentials.from_authorized_user_file(
                str(self._token_file), self._scopes
            )

        if credentials and credentials.valid:
            return credentials

        if credentials and credentials.expired and credentials.refresh_token:
            self._logger.info("Refreshing expired Gmail OAuth token.")
            credentials.refresh(Request())
            self._save_token(credentials)
            return credentials

        if not self._credentials_file.exists():
            raise GmailAuthError(
                f"OAuth client secret not found at '{self._credentials_file}'. "
                "Download it from Google Cloud Console and set GMAIL_CREDENTIALS_FILE."
            )

        self._logger.info("Starting interactive Gmail OAuth 2.0 consent flow.")
        flow = InstalledAppFlow.from_client_secrets_file(
            str(self._credentials_file), self._scopes
        )
        credentials = flow.run_local_server(port=0)
        self._save_token(credentials)
        return credentials

    def _save_token(self, credentials: Credentials) -> None:
        self._token_file.parent.mkdir(parents=True, exist_ok=True)
        self._token_file.write_text(credentials.to_json(), encoding="utf-8")
        # NOTE: the token path (not its contents) is safe to log.
        self._logger.info("Stored Gmail OAuth token at '%s'.", self._token_file)

    def authenticate(self):
        """Force authentication (used by the ``auth`` CLI command)."""
        return self.service

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _execute(self, request, description: str):
        """Execute a Gmail request with retries on transient failures."""

        def _on_retry(attempt: int, exc: BaseException) -> None:
            self._logger.warning(
                "Transient error on %s (attempt %d/%d): %s",
                description,
                attempt,
                self._max_retries,
                exc,
            )

        return retry_call(
            request.execute,
            retries=self._max_retries,
            backoff=self._backoff,
            sleeper=self._sleeper,
            on_retry=_on_retry,
        )

    # ------------------------------------------------------------------ #
    # Reading
    # ------------------------------------------------------------------ #
    def list_message_ids(self, query: str, max_results: int = 100) -> list[str]:
        """Return message ids matching ``query`` (paginated)."""
        ids: list[str] = []
        page_token: str | None = None
        service = self.service

        while len(ids) < max_results:
            remaining = max_results - len(ids)
            request = (
                service.users()
                .messages()
                .list(
                    userId="me",
                    q=query,
                    maxResults=min(remaining, _MAX_PAGE_SIZE),
                    pageToken=page_token,
                )
            )
            response = self._execute(request, "messages.list")
            for message in response.get("messages", []):
                ids.append(message["id"])
            page_token = response.get("nextPageToken")
            if not page_token:
                break

        return ids[:max_results]

    def get_email(self, message_id: str) -> RawEmail:
        """Fetch a single message and return its parsed content."""
        request = (
            self.service.users()
            .messages()
            .get(userId="me", id=message_id, format="raw")
        )
        response = self._execute(request, f"messages.get({message_id})")
        raw_data = response.get("raw", "")
        raw_bytes = base64.urlsafe_b64decode(raw_data.encode("ascii"))
        parsed = parse_raw_email(raw_bytes)
        parsed.message_id = message_id
        parsed.thread_id = response.get("threadId", "")
        parsed.snippet = response.get("snippet", "")
        return parsed

    def fetch_emails_by_ids(
        self, message_ids: list[str]
    ) -> tuple[list[RawEmail], list[tuple[str, str]]]:
        """Fetch several messages, tolerating individual failures.

        Returns ``(emails, failures)`` where ``failures`` is a list of
        ``(message_id, error_message)`` for messages that could not be fetched
        even after retries.
        """
        emails: list[RawEmail] = []
        failures: list[tuple[str, str]] = []
        for message_id in message_ids:
            try:
                emails.append(self.get_email(message_id))
            except (HttpError, OSError) as error:
                self._logger.warning("Failed to fetch message %s: %s", message_id, error)
                failures.append((message_id, str(error)))
        return emails, failures

    def fetch_job_emails(self, query: str, max_results: int = 100) -> list[RawEmail]:
        """Fetch and parse all messages matching ``query`` (retains partial results)."""
        message_ids = self.list_message_ids(query, max_results)
        self._logger.info("Fetched %d matching message ids.", len(message_ids))
        emails, _failures = self.fetch_emails_by_ids(message_ids)
        return emails

    # ------------------------------------------------------------------ #
    # Sending (Milestone 4)
    # ------------------------------------------------------------------ #
    def send_message(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        attachments: list[EmailAttachment] | None = None,
        cc: str | None = None,
    ) -> dict:
        """Send a plain-text email (with optional attachments) via the Gmail API.

        The caller is responsible for having already obtained the user's
        **explicit approval**; this method performs no confirmation of its own.
        Returns ``{"id", "threadId", "labelIds"}`` for the sent message.
        """
        message = build_mime_message(
            to=to, subject=subject, body=body, cc=cc, attachments=attachments
        )
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        request = (
            self.service.users()
            .messages()
            .send(userId="me", body={"raw": raw})
        )
        try:
            response = self._execute(request, "messages.send")
        except HttpError as exc:
            raise GmailSendError(f"Gmail rejected the message: {exc}") from exc

        self._logger.info("Sent Gmail message %s.", response.get("id", "?"))
        return {
            "id": response.get("id", ""),
            "threadId": response.get("threadId", ""),
            "labelIds": response.get("labelIds", []),
        }

    # ------------------------------------------------------------------ #
    # Reply detection (v5)
    # ------------------------------------------------------------------ #
    def thread_reply_snippet(self, thread_id: str) -> str:
        """Return the snippet of the first non-sent message in a thread.

        An empty string means no reply has arrived yet. This only reads the
        thread metadata (no bodies are stored), and is used by the "Check
        responses" button on the Application History page.
        """
        if not (thread_id or "").strip():
            return ""
        request = (
            self.service.users()
            .threads()
            .get(
                userId="me",
                id=thread_id,
                format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            )
        )
        response = self._execute(request, f"threads.get({thread_id})")
        for message in response.get("messages", []):
            if "SENT" not in (message.get("labelIds") or []):
                return (message.get("snippet") or "Reply received").strip()
        return ""


def build_mime_message(
    *,
    to: str,
    subject: str,
    body: str,
    cc: str | None = None,
    attachments: list[EmailAttachment] | None = None,
) -> EmailMessage:
    """Build a :class:`EmailMessage` for sending (plain text + attachments)."""
    message = EmailMessage()
    message["To"] = to
    if cc:
        message["Cc"] = cc
    message["Subject"] = subject
    message.set_content(body or "")

    for attachment in attachments or []:
        maintype, _, subtype = (attachment.mimetype or "application/octet-stream").partition("/")
        message.add_attachment(
            attachment.data,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=attachment.filename,
        )
    return message


def create_default_gmail_client() -> GmailClient:
    """Build a :class:`GmailClient` from environment-driven settings."""
    settings = get_settings()
    return GmailClient(
        credentials_file=settings.gmail_credentials_file,
        token_file=settings.gmail_token_file,
        scopes=settings.gmail_scopes,
        max_retries=settings.sync_max_retries,
        backoff=settings.sync_retry_backoff,
    )
