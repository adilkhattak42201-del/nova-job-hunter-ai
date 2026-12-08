"""Integrations package: external services (Gmail API)."""

from integrations.gmail_client import GmailAuthError, GmailClient, create_default_gmail_client

__all__ = ["GmailClient", "GmailAuthError", "create_default_gmail_client"]
