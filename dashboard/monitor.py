"""Background job-collection monitoring for the dashboard.

The service runs the Milestone 1 pipeline on a timer inside a daemon thread.
Its state (enabled flag, interval, last/next run, last error, run count) lives
in the ``sync_state`` table, so monitoring survives a dashboard restart and can
be resumed automatically.

The module deliberately has **no Streamlit import** - the run itself is
injected as a factory, which keeps it unit-testable with a fake pipeline.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from config.logging_config import get_logger
from database.history import EmailHistoryRepository
from database.models import utcnow

# Sync-state keys owned by the monitor.
STATE_ENABLED = "monitor_enabled"
STATE_INTERVAL = "monitor_interval_seconds"
STATE_LAST_RUN = "monitor_last_run_at"
STATE_NEXT_RUN = "monitor_next_run_at"
STATE_LAST_ERROR = "monitor_last_error"
STATE_RUN_COUNT = "monitor_run_count"
STATE_LAST_SUMMARY = "monitor_last_summary"

DEFAULT_INTERVAL_SECONDS = 300  # 5 minutes
MIN_INTERVAL_SECONDS = 30

# Factory returning a summary dict for one collection cycle.
RunFactory = Callable[[], dict]


@dataclass
class MonitoringStatus:
    """A snapshot of the monitor state (all values read from the database)."""

    enabled: bool
    running: bool
    interval_seconds: int
    last_run_at: str | None
    next_run_at: str | None
    last_error: str | None
    run_count: int
    last_summary: dict | None


class MonitoringService:
    """Timer-driven, restart-safe collection monitor."""

    def __init__(
        self,
        history_repository: EmailHistoryRepository,
        run_factory: RunFactory,
    ) -> None:
        self._history = history_repository
        self._run_factory = run_factory
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._logger = get_logger("nova.monitor")

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #
    def is_enabled(self) -> bool:
        return (self._history.get_state(STATE_ENABLED) or "false").lower() == "true"

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def interval_seconds(self) -> int:
        raw = self._history.get_state(STATE_INTERVAL)
        if raw:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = DEFAULT_INTERVAL_SECONDS
        else:
            # Fall back to configured setting so the cycle is configurable.
            try:
                from config.settings import get_settings

                value = int(get_settings().monitor_interval_seconds)
            except Exception:
                value = DEFAULT_INTERVAL_SECONDS
        return max(value, MIN_INTERVAL_SECONDS)

    def status(self) -> MonitoringStatus:
        last_summary_raw = self._history.get_state(STATE_LAST_SUMMARY)
        last_summary = None
        if last_summary_raw:
            try:
                last_summary = json.loads(last_summary_raw)
            except (ValueError, TypeError):
                last_summary = None

        return MonitoringStatus(
            enabled=self.is_enabled(),
            running=self.is_running(),
            interval_seconds=self.interval_seconds(),
            last_run_at=self._history.get_state(STATE_LAST_RUN),
            next_run_at=self._history.get_state(STATE_NEXT_RUN),
            last_error=self._history.get_state(STATE_LAST_ERROR) or None,
            run_count=int(self._history.get_state(STATE_RUN_COUNT) or 0),
            last_summary=last_summary,
        )

    # ------------------------------------------------------------------ #
    # Control
    # ------------------------------------------------------------------ #
    def start(self, interval_seconds: int | None = None) -> MonitoringStatus:
        """Enable monitoring and (re)start the background thread."""
        if interval_seconds is None:
            try:
                from config.settings import get_settings

                interval_seconds = int(get_settings().monitor_interval_seconds)
            except Exception:
                interval_seconds = None
        if interval_seconds is not None:
            self._history.set_state(
                STATE_INTERVAL, str(max(int(interval_seconds), MIN_INTERVAL_SECONDS))
            )
        self._history.set_state(STATE_ENABLED, "true")
        self._history.set_state(STATE_LAST_ERROR, "")

        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop_event.clear()
                self._thread = threading.Thread(
                    target=self._loop, name="nova-monitor", daemon=True
                )
                self._thread.start()
                self._logger.info(
                    "Monitoring started (interval=%ds).", self.interval_seconds()
                )
        self._schedule_next()
        return self.status()

    def stop(self) -> MonitoringStatus:
        """Disable monitoring and stop the background thread gracefully."""
        self._history.set_state(STATE_ENABLED, "false")
        self._history.set_state(STATE_NEXT_RUN, "")
        self._stop_event.set()

        with self._lock:
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        self._thread = None
        self._logger.info("Monitoring stopped.")
        return self.status()

    def resume_if_enabled(self) -> None:
        """Restart the timer thread when monitoring was left enabled.

        Called on dashboard start-up so monitoring survives an app restart.
        """
        if self.is_enabled() and not self.is_running():
            self.start()

    def run_now(self) -> dict:
        """Run a single collection cycle immediately."""
        return self._run_once()

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _loop(self) -> None:
        while not self._stop_event.is_set():
            interval = self.interval_seconds()
            # Wait first, waking early if stopped.
            if self._stop_event.wait(timeout=interval):
                break
            if not self.is_enabled():
                break
            self._run_once()

    def _run_once(self) -> dict:
        """Execute the injected pipeline factory and record the outcome."""
        try:
            summary = self._run_factory() or {}
            self._history.set_state(STATE_LAST_RUN, utcnow().isoformat())
            self._history.set_state(STATE_LAST_ERROR, "")
            self._history.set_state(STATE_LAST_SUMMARY, json.dumps(summary, default=str))
            count = int(self._history.get_state(STATE_RUN_COUNT) or 0) + 1
            self._history.set_state(STATE_RUN_COUNT, str(count))
            self._logger.info("Monitoring run completed: %s", summary)
            return summary
        except Exception as exc:  # noqa: BLE001 - a failed run must not kill the thread
            self._logger.exception("Monitoring run failed.")
            self._history.set_state(STATE_LAST_ERROR, str(exc))
            return {"error": str(exc)}
        finally:
            self._schedule_next()

    def _schedule_next(self) -> None:
        if not self.is_enabled():
            self._history.set_state(STATE_NEXT_RUN, "")
            return
        next_run = datetime.now(timezone.utc) + timedelta(seconds=self.interval_seconds())
        self._history.set_state(STATE_NEXT_RUN, next_run.isoformat())
