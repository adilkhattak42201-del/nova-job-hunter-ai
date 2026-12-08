"""Tests for the restart-safe background monitoring service."""

from __future__ import annotations

from dashboard.monitor import MonitoringService


def test_run_now_records_success_state(history_repository):
    service = MonitoringService(history_repository, lambda: {"jobs_saved": 2})

    result = service.run_now()

    assert result == {"jobs_saved": 2}
    status = service.status()
    assert status.run_count == 1
    assert status.last_run_at is not None
    assert status.last_error is None
    assert status.last_summary == {"jobs_saved": 2}


def test_run_now_records_failure_without_raising(history_repository):
    def _boom() -> dict:
        raise RuntimeError("gmail unavailable")

    service = MonitoringService(history_repository, _boom)

    result = service.run_now()

    assert result.get("error") == "gmail unavailable"
    assert service.status().last_error == "gmail unavailable"


def test_start_and_stop_toggle_enabled_state(history_repository):
    service = MonitoringService(history_repository, lambda: {})

    assert service.is_enabled() is False
    service.start(interval_seconds=3600)
    try:
        assert service.is_enabled() is True
        assert service.is_running() is True
    finally:
        service.stop()

    assert service.is_enabled() is False
    assert service.is_running() is False


def test_status_is_restart_safe(history_repository):
    # Simulate a monitor that was left enabled before a restart.
    history_repository.set_state("monitor_enabled", "true")
    history_repository.set_state("monitor_interval_seconds", "120")

    service = MonitoringService(history_repository, lambda: {})
    assert service.is_enabled() is True
    assert service.interval_seconds() == 120
