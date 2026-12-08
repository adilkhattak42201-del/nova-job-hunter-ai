"""Read/write helper for the dashboard settings page.

Settings follow the same precedence as Milestone 1 (environment variable >
``config/nova.ini`` > built-in default). The dashboard can only *write* the INI
file; environment variables always win, so the UI surfaces a warning when an
env var shadows an edited value.
"""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from config.settings import BASE_DIR, get_settings, reset_settings_cache

CONFIG_PATH: Path = BASE_DIR / "config" / "nova.ini"
EXAMPLE_PATH: Path = BASE_DIR / "config" / "nova.example.ini"


@dataclass(frozen=True)
class SettingSpec:
    """Describes one editable setting and where it is stored."""

    key: str            # attribute on ``Settings``
    section: str        # INI section
    ini_key: str        # INI key
    env_name: str       # environment variable name
    label: str
    kind: str = "text"  # "text" | "int" | "float" | "bool" | "list"
    help: str = ""


# Settings exposed on the Settings page.
SETTING_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("gmail_query", "gmail", "query", "GMAIL_QUERY",
                "Gmail search query", "text",
                "Gmail search filter used to find job-alert emails."),
    SettingSpec("gmail_max_results", "gmail", "max_results", "GMAIL_MAX_RESULTS",
                "Max emails per run", "int",
                "Upper bound on matching emails fetched in one run."),
    SettingSpec("gmail_trusted_senders", "gmail", "trusted_senders", "GMAIL_TRUSTED_SENDERS",
                "Trusted senders", "list",
                "Comma-separated allow-list of sender addresses."),
    SettingSpec("sync_incremental", "sync", "incremental", "NOVA_SYNC_INCREMENTAL",
                "Incremental sync", "bool",
                "When on, only emails not seen before are processed."),
    SettingSpec("sync_max_retries", "sync", "max_retries", "NOVA_MAX_RETRIES",
                "Max retries", "int",
                "Attempts (including the first) for transient Gmail/network errors."),
    SettingSpec("sync_retry_backoff", "sync", "retry_backoff_seconds", "NOVA_RETRY_BACKOFF",
                "Retry backoff (s)", "float",
                "Base delay in seconds for exponential backoff."),
    SettingSpec("min_confidence", "sync", "min_confidence", "NOVA_MIN_CONFIDENCE",
                "Min confidence", "float",
                "Jobs below this confidence are flagged as needing review."),
    # --- Milestone 3: Gemini CV matching ---
    SettingSpec("gemini_api_key", "gemini", "api_key", "GEMINI_API_KEY",
                "Gemini API key", "text",
                "Google Gemini API key used for CV match scoring (blank = heuristic only)."),
    SettingSpec("gemini_model", "gemini", "model", "GEMINI_MODEL",
                "Gemini model", "text",
                "Model name used for match scoring, e.g. gemini-1.5-flash."),
    SettingSpec("gemini_timeout", "gemini", "timeout", "GEMINI_TIMEOUT",
                "Gemini timeout (s)", "float",
                "Request timeout in seconds for Gemini calls."),
    # --- Milestone 3: job discovery ---
    SettingSpec("cv_path", "discovery", "cv_path", "NOVA_CV_PATH",
                "CV path", "text",
                "Path to your CV (PDF or plain text) used as the matching reference."),
    SettingSpec("discovery_location", "discovery", "default_location", "NOVA_DISCOVERY_LOCATION",
                "Default location", "text",
                "Location applied when a job search does not specify one."),
    SettingSpec("discovery_providers", "discovery", "providers", "NOVA_DISCOVERY_PROVIDERS",
                "Discovery providers", "list",
                "Comma-separated subset of providers to use (blank = all)."),
    # --- Automation: auto-apply + autopilot ---
    SettingSpec("auto_apply_enabled", "automation", "auto_apply_enabled", "NOVA_AUTO_APPLY_ENABLED",
                "Auto-apply at threshold", "bool",
                "When on, jobs scoring at or above the threshold are applied to automatically."),
    SettingSpec("auto_apply_threshold", "automation", "auto_apply_threshold", "NOVA_AUTO_APPLY_THRESHOLD",
                "Auto-apply threshold (%)", "float",
                "Minimum CV match score (0-100) required for automatic application."),
    SettingSpec("auto_apply_whatsapp", "automation", "auto_apply_whatsapp", "NOVA_AUTO_APPLY_WHATSAPP",
                "Auto-apply WhatsApp jobs", "bool",
                "Allow jobs found in WhatsApp groups to be auto-applied when they match."),
    SettingSpec("autopilot_roles", "automation", "roles", "NOVA_AUTOPILOT_ROLES",
                "Autopilot roles", "list",
                "Comma-separated job titles searched automatically while monitoring is ON."),
    SettingSpec("strict_location_filter", "automation", "strict_location_filter", "NOVA_STRICT_LOCATION",
                "Strict location filter", "bool",
                "Only keep Karachi / Pakistan and Remote jobs; hide foreign on-site roles."),
    SettingSpec("monitor_interval_seconds", "automation", "monitor_interval_seconds", "NOVA_MONITOR_INTERVAL",
                "Auto-cycle interval (seconds)", "int",
                "How often NOVA runs the full cycle while monitoring is ON (e.g. 300 = 5 minutes)."),
    SettingSpec("today_only", "automation", "today_only", "NOVA_TODAY_ONLY",
                "Today's Date Only", "bool",
                "When on, the dashboard and auto-cycle focus on jobs discovered today (local time)."),
    SettingSpec("web_form_auto_apply_enabled", "automation", "web_form_auto_apply", "NOVA_WEB_FORM_AUTO_APPLY",
                "Web form auto-apply (Playwright)", "bool",
                "For 80%+ jobs with no email but a valid apply URL, try to fill/submit the form automatically."),
    SettingSpec("web_form_headless", "automation", "web_form_headless", "NOVA_WEB_FORM_HEADLESS",
                "Run web form in headless mode", "bool",
                "Run Playwright browser headless (off = visible browser window for debugging)."),
    # --- WhatsApp ---
    SettingSpec("whatsapp_inbox_dir", "whatsapp", "inbox_dir", "NOVA_WHATSAPP_INBOX",
                "WhatsApp inbox folder", "text",
                "Folder watched for exported WhatsApp chat .txt files."),
    SettingSpec("whatsapp_number", "whatsapp", "number", "NOVA_WHATSAPP_NUMBER",
                "Your WhatsApp number", "text",
                "Used to build click-to-send WhatsApp alert links (no data is uploaded)."),
    # --- Notifications ---
    SettingSpec("notify_whatsapp_enabled", "notifications", "whatsapp", "NOVA_NOTIFY_WHATSAPP",
                "WhatsApp alerts", "bool",
                "Show WhatsApp alert links for new matches and applications."),
    SettingSpec("notify_email_enabled", "notifications", "email", "NOVA_NOTIFY_EMAIL",
                "Email alerts", "bool",
                "Send a short email alert to your contact email after auto-apply events."),
    SettingSpec("notify_voice_enabled", "notifications", "voice", "NOVA_NOTIFY_VOICE",
                "Voice alerts", "bool",
                "Read auto-apply and review notifications aloud in the browser (Web Speech API)."),
    SettingSpec("notify_desktop_enabled", "notifications", "desktop", "NOVA_NOTIFY_DESKTOP",
                "Windows popup notifications", "bool",
                "Show a Windows desktop toast when a new 80%+ job is auto-applied or a 70–79% job needs review."),
    SettingSpec("dashboard_url", "notifications", "dashboard_url", "NOVA_DASHBOARD_URL",
                "Dashboard URL", "text",
                "Local NOVA URL opened when a Windows toast notification is clicked."),
    # --- Agent ---
    SettingSpec("agent_name", "agent", "name", "NOVA_AGENT_NAME",
                "Agent name", "text",
                "Display name used by the in-app assistant."),
    SettingSpec("others_categories", "agent", "others_categories", "NOVA_OTHERS_CATEGORIES",
                "Jobs-for-others categories", "list",
                "Comma-separated categories offered on the Jobs for Others page."),
    # --- Milestone 4: applicant profile ---
    SettingSpec("applicant_name", "applicant", "name", "NOVA_APPLICANT_NAME",
                "Full name", "text",
                "Your name, used in the application signature."),
    SettingSpec("applicant_email", "applicant", "email", "NOVA_APPLICANT_EMAIL",
                "Contact email", "text",
                "Contact email shown in the signature (does not change the Gmail sender)."),
    SettingSpec("applicant_github", "applicant", "github_url", "NOVA_GITHUB_URL",
                "GitHub URL", "text",
                "Public GitHub profile link included in application emails."),
    SettingSpec("applicant_linkedin", "applicant", "linkedin_url", "NOVA_LINKEDIN_URL",
                "LinkedIn URL", "text",
                "Public LinkedIn profile link included in application emails."),
    SettingSpec("log_level", "logging", "level", "NOVA_LOG_LEVEL",
                "Log level", "text",
                "DEBUG | INFO | WARNING | ERROR."),
)


def effective_values() -> dict[str, Any]:
    """Return the currently effective value for every editable setting."""
    settings = get_settings()
    return {spec.key: getattr(settings, spec.key) for spec in SETTING_SPECS}


def env_overrides() -> set[str]:
    """Return the INI keys shadowed by a non-empty environment variable."""
    shadowed: set[str] = set()
    for spec in SETTING_SPECS:
        value = os.getenv(spec.env_name)
        if value is not None and value.strip() != "":
            shadowed.add(spec.ini_key)
    return shadowed


def save_config(updates: Mapping[str, Mapping[str, str]]) -> Path:
    """Merge ``{section: {key: value}}`` into ``config/nova.ini``.

    The file is created from ``config/nova.example.ini`` the first time so the
    user keeps the documented defaults and comments.
    """
    parser = configparser.ConfigParser()
    if CONFIG_PATH.exists():
        parser.read(CONFIG_PATH, encoding="utf-8")
    elif EXAMPLE_PATH.exists():
        parser.read(EXAMPLE_PATH, encoding="utf-8")

    for section, values in updates.items():
        if not parser.has_section(section):
            parser.add_section(section)
        for key, value in values.items():
            parser.set(section, key, str(value))

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CONFIG_PATH.open("w", encoding="utf-8") as handle:
        parser.write(handle)

    # Drop the cached Settings so the next read reflects the change.
    reset_settings_cache()
    return CONFIG_PATH


def build_updates(values: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Convert a ``{setting_key: value}`` mapping into INI-shaped updates."""
    updates: dict[str, dict[str, str]] = {}
    for spec in SETTING_SPECS:
        if spec.key not in values:
            continue
        raw = values[spec.key]
        if spec.kind == "bool":
            text = "true" if bool(raw) else "false"
        elif spec.kind == "list":
            items = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
            text = ",".join(str(item).strip() for item in items if str(item).strip())
        else:
            text = str(raw)
        updates.setdefault(spec.section, {})[spec.ini_key] = text
    return updates
