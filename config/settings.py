"""Central application settings for NOVA Job Hunter AI.

Configuration is resolved with the following precedence (highest first):

1. **Environment variables** (optionally loaded from a local ``.env`` file).
2. **INI file** ``config/nova.ini`` (a copy of ``config/nova.example.ini``).
3. Built-in defaults.

Credentials are NEVER hardcoded - the Gmail OAuth client secret and the
resulting token live in files referenced by configuration only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from config.loader import load_ini

# Project root = one level above this file's directory.
BASE_DIR: Path = Path(__file__).resolve().parent.parent

# Load variables from "<project root>/.env" if it exists.
load_dotenv(BASE_DIR / ".env")

# Gmail scopes. Read-only access is required to collect job alerts; the send
# scope (Milestone 4) is required to submit job applications through the Gmail
# API. Both are requested by default; narrow them via ``GMAIL_SCOPES`` if needed.
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
DEFAULT_GMAIL_SCOPES: tuple[str, ...] = (GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE)

# Default trusted job-alert senders (official alert addresses/domains).
DEFAULT_TRUSTED_SENDERS: tuple[str, ...] = (
    "jobs-listings@linkedin.com",
    "jobalerts-noreply@linkedin.com",
    "alert@indeed.com",
    "donotreply@indeed.com",
    "noreply@rozee.pk",
    "alerts@rozee.pk",
    "no-reply@mustakbil.com",
    "noreply@bayt.com",
    "noreply@glassdoor.com",
)

DEFAULT_GMAIL_QUERY = (
    "from:(jobs-listings@linkedin.com OR jobalerts-noreply@linkedin.com "
    "OR alert@indeed.com OR donotreply@indeed.com OR rozee.pk OR mustakbil.com OR bayt.com OR glassdoor.com) newer_than:30d"
)


def _resolve_path(raw: str, default: Path) -> Path:
    """Resolve a path string; relative paths are anchored at ``BASE_DIR``."""
    if not raw:
        return default
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = BASE_DIR / candidate
    return candidate


# --------------------------------------------------------------------------- #
# Configuration file (optional) - loaded once at import time.
# --------------------------------------------------------------------------- #
_config_path = _resolve_path(
    os.getenv("NOVA_CONFIG_FILE", ""), BASE_DIR / "config" / "nova.ini"
)
_INI: dict[str, dict[str, str]] = load_ini(_config_path)


def _raw(section: str, key: str, env_name: str, default: str) -> str:
    """Resolve a single setting: env var -> INI -> default."""
    env_value = os.getenv(env_name)
    if env_value is not None and env_value.strip() != "":
        return env_value
    ini_value = _INI.get(section, {}).get(key)
    if ini_value is not None and ini_value.strip() != "":
        return ini_value
    return default


def _as_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_float(value: str, default: float) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_list(value: str, default: tuple[str, ...]) -> tuple[str, ...]:
    if not value or not value.strip():
        return default
    items = [item.strip().lower() for item in value.split(",") if item.strip()]
    return tuple(items) or default


def _as_text_list(value: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """Parse a comma-separated list preserving the original case."""
    if not value or not value.strip():
        return default
    items = [item.strip() for item in value.split(",") if item.strip()]
    return tuple(items) or default


def _env_path(name: str, default: Path) -> Path:
    """Resolve a path from an env var, relative paths are anchored at BASE_DIR."""
    return _resolve_path(os.getenv(name, ""), default)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings."""

    base_dir: Path = BASE_DIR
    config_file: Path = _config_path
    data_dir: Path = field(default_factory=lambda: _env_path("NOVA_DATA_DIR", BASE_DIR / "data"))
    logs_dir: Path = field(default_factory=lambda: _env_path("NOVA_LOGS_DIR", BASE_DIR / "logs"))

    database_url: str = field(
        default_factory=lambda: _raw("database", "url", "NOVA_DATABASE_URL", "")
    )

    # --- Gmail / OAuth ---
    gmail_credentials_file: Path = field(
        default_factory=lambda: _resolve_path(
            _raw("gmail", "credentials_file", "GMAIL_CREDENTIALS_FILE", "credentials.json"),
            BASE_DIR / "credentials.json",
        )
    )
    gmail_token_file: Path = field(
        default_factory=lambda: _resolve_path(
            _raw("gmail", "token_file", "GMAIL_TOKEN_FILE", "data/token.json"),
            BASE_DIR / "data" / "token.json",
        )
    )
    gmail_query: str = field(
        default_factory=lambda: _raw("gmail", "query", "GMAIL_QUERY", DEFAULT_GMAIL_QUERY)
    )
    gmail_max_results: int = field(
        default_factory=lambda: _as_int(
            _raw("gmail", "max_results", "GMAIL_MAX_RESULTS", "100"), 100
        )
    )
    gmail_trusted_senders: tuple[str, ...] = field(
        default_factory=lambda: _as_list(
            _raw("gmail", "trusted_senders", "GMAIL_TRUSTED_SENDERS", ""),
            DEFAULT_TRUSTED_SENDERS,
        )
    )
    gmail_scopes: tuple[str, ...] = field(
        default_factory=lambda: _as_text_list(
            _raw("gmail", "scopes", "GMAIL_SCOPES", ""), DEFAULT_GMAIL_SCOPES
        )
    )

    # --- Incremental sync / retries ---
    sync_incremental: bool = field(
        default_factory=lambda: _as_bool(
            _raw("sync", "incremental", "NOVA_SYNC_INCREMENTAL", "true"), True
        )
    )
    sync_max_retries: int = field(
        default_factory=lambda: _as_int(
            _raw("sync", "max_retries", "NOVA_MAX_RETRIES", "3"), 3
        )
    )
    sync_retry_backoff: float = field(
        default_factory=lambda: _as_float(
            _raw("sync", "retry_backoff_seconds", "NOVA_RETRY_BACKOFF", "1.5"), 1.5
        )
    )
    min_confidence: float = field(
        default_factory=lambda: _as_float(
            _raw("sync", "min_confidence", "NOVA_MIN_CONFIDENCE", "0.5"), 0.5
        )
    )

    # --- Milestone 3: Gemini CV matching ---
    gemini_api_key: str = field(
        default_factory=lambda: _raw("gemini", "api_key", "GEMINI_API_KEY", "")
    )
    gemini_model: str = field(
        default_factory=lambda: _raw(
            "gemini", "model", "GEMINI_MODEL", "gemini-2.5-flash"
        )
    )
    gemini_timeout: float = field(
        default_factory=lambda: _as_float(
            _raw("gemini", "timeout", "GEMINI_TIMEOUT", "30"), 30.0
        )
    )
    cv_path: Path = field(
        default_factory=lambda: _resolve_path(
            _raw("discovery", "cv_path", "NOVA_CV_PATH", "data/cv.pdf"),
            BASE_DIR / "data" / "cv.pdf",
        )
    )

    # --- Milestone 3: job discovery ---
    discovery_location: str = field(
        default_factory=lambda: _raw(
            "discovery", "default_location", "NOVA_DISCOVERY_LOCATION", "Karachi, Pakistan"
        )
    )
    discovery_providers: tuple[str, ...] = field(
        default_factory=lambda: _as_text_list(
            _raw("discovery", "providers", "NOVA_DISCOVERY_PROVIDERS", ""), ()
        )
    )

    # --- Automation: auto-apply, autopilot and notifications (v5) ---
    auto_apply_enabled: bool = field(
        default_factory=lambda: _as_bool(
            _raw("automation", "auto_apply_enabled", "NOVA_AUTO_APPLY_ENABLED", "true"), True
        )
    )
    auto_apply_threshold: float = field(
        default_factory=lambda: _as_float(
            _raw("automation", "auto_apply_threshold", "NOVA_AUTO_APPLY_THRESHOLD", "80"), 80.0
        )
    )
    auto_apply_whatsapp: bool = field(
        default_factory=lambda: _as_bool(
            _raw("automation", "auto_apply_whatsapp", "NOVA_AUTO_APPLY_WHATSAPP", "true"), True
        )
    )
    autopilot_roles: tuple[str, ...] = field(
        default_factory=lambda: _as_text_list(
            _raw(
                "automation",
                "roles",
                "NOVA_AUTOPILOT_ROLES",
                "Python Developer, AI Developer, Data Analyst, n8n Automation, Virtual Assistant",
            ),
            (
                "Python Developer",
                "AI Developer",
                "Data Analyst",
                "n8n Automation",
                "Virtual Assistant",
            ),
        )
    )
    strict_location_filter: bool = field(
        default_factory=lambda: _as_bool(
            _raw("automation", "strict_location_filter", "NOVA_STRICT_LOCATION", "true"), True
        )
    )
    monitor_interval_seconds: int = field(
        default_factory=lambda: _as_int(
            _raw("automation", "monitor_interval_seconds", "NOVA_MONITOR_INTERVAL", "300"), 300
        )
    )
    today_only: bool = field(
        default_factory=lambda: _as_bool(
            _raw("automation", "today_only", "NOVA_TODAY_ONLY", "true"), True
        )
    )
    web_form_auto_apply_enabled: bool = field(
        default_factory=lambda: _as_bool(
            _raw("automation", "web_form_auto_apply", "NOVA_WEB_FORM_AUTO_APPLY", "true"), True
        )
    )
    web_form_headless: bool = field(
        default_factory=lambda: _as_bool(
            _raw("automation", "web_form_headless", "NOVA_WEB_FORM_HEADLESS", "true"), True
        )
    )

    # --- WhatsApp group job inbox (imported / exported chat text) ---
    whatsapp_inbox_dir: Path = field(
        default_factory=lambda: _env_path(
            "NOVA_WHATSAPP_INBOX", BASE_DIR / "data" / "whatsapp_inbox"
        )
    )
    whatsapp_number: str = field(
        default_factory=lambda: _raw(
            "whatsapp", "number", "NOVA_WHATSAPP_NUMBER", ""
        )
    )

    # --- Notification channels ---
    notify_whatsapp_enabled: bool = field(
        default_factory=lambda: _as_bool(
            _raw("notifications", "whatsapp", "NOVA_NOTIFY_WHATSAPP", "false"), False
        )
    )
    notify_email_enabled: bool = field(
        default_factory=lambda: _as_bool(
            _raw("notifications", "email", "NOVA_NOTIFY_EMAIL", "false"), False
        )
    )
    notify_voice_enabled: bool = field(
        default_factory=lambda: _as_bool(
            _raw("notifications", "voice", "NOVA_NOTIFY_VOICE", "true"), True
        )
    )
    notify_desktop_enabled: bool = field(
        default_factory=lambda: _as_bool(
            _raw("notifications", "desktop", "NOVA_NOTIFY_DESKTOP", "true"), True
        )
    )
    dashboard_url: str = field(
        default_factory=lambda: _raw(
            "notifications", "dashboard_url", "NOVA_DASHBOARD_URL", "http://localhost:8501"
        )
    )

    # --- Agent identity / chat ---
    agent_name: str = field(
        default_factory=lambda: _raw("agent", "name", "NOVA_AGENT_NAME", "NOVA")
    )
    others_categories: tuple[str, ...] = field(
        default_factory=lambda: _as_text_list(
            _raw(
                "agent",
                "others_categories",
                "NOVA_OTHERS_CATEGORIES",
                "Office Boy, Driver, Security Guard, Cleaner, Cook, Helper, Delivery Rider",
            ),
            (
                "Office Boy",
                "Driver",
                "Security Guard",
                "Cleaner",
                "Cook",
                "Helper",
                "Delivery Rider",
            ),
        )
    )

    # --- Milestone 4: applicant profile (used to compose applications) ---
    applicant_name: str = field(
        default_factory=lambda: _raw("applicant", "name", "NOVA_APPLICANT_NAME", "")
    )
    applicant_email: str = field(
        default_factory=lambda: _raw("applicant", "email", "NOVA_APPLICANT_EMAIL", "")
    )
    applicant_github: str = field(
        default_factory=lambda: _raw("applicant", "github_url", "NOVA_GITHUB_URL", "")
    )
    applicant_linkedin: str = field(
        default_factory=lambda: _raw("applicant", "linkedin_url", "NOVA_LINKEDIN_URL", "")
    )

    log_level: str = field(
        default_factory=lambda: _raw("logging", "level", "NOVA_LOG_LEVEL", "INFO")
    )

    def ensure_directories(self) -> None:
        """Create runtime directories if they do not exist yet."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.whatsapp_inbox_dir.mkdir(parents=True, exist_ok=True)

    @property
    def resolved_database_url(self) -> str:
        """Return the database URL, defaulting to a SQLite file under ``data/``."""
        if self.database_url:
            if self.database_url.startswith("sqlite:///") and not self.database_url.startswith(
                "sqlite:////"
            ):
                relative = self.database_url.replace("sqlite:///", "", 1)
                db_path = Path(relative)
                if not db_path.is_absolute():
                    db_path = self.base_dir / db_path
                return f"sqlite:///{db_path.as_posix()}"
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'nova_jobs.db').as_posix()}"


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return a cached ``Settings`` instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.ensure_directories()
    return _settings


def reset_settings_cache() -> None:
    """Clear the cached settings (used by tests)."""
    global _settings
    _settings = None
