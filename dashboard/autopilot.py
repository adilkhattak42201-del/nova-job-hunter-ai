"""Wiring helpers that connect the dashboard data layer to the v5 engines.

Keeping the construction here means the monitor thread, the "Run Now" buttons
and the pages all use exactly the same services and settings.
"""

from __future__ import annotations

from config.settings import get_settings
from core.auto_apply import AutoApplyEngine
from core.automation import AutomationEngine
from dashboard.data import DashboardData


def build_automation(data: DashboardData, *, matcher=None) -> AutomationEngine:
    """Build a full autopilot engine bound to the dashboard database."""
    return AutomationEngine(
        data.jobs_repository,
        data.history_repository,
        data.applications_repository,
        data.approvals_repository,
        data.notifications_repository,
        data.whatsapp_repository,
        settings=get_settings(),
        matcher=matcher,
    )


def build_auto_apply(data: DashboardData, *, matcher=None) -> AutoApplyEngine:
    """Build the auto-apply engine (scoring + approvals)."""
    return AutoApplyEngine(
        data.jobs_repository,
        data.applications_repository,
        data.approvals_repository,
        data.notifications_repository,
        settings=get_settings(),
        matcher=matcher,
    )


def run_cycle(data: DashboardData, **kwargs) -> dict:
    """Run one full autopilot cycle and return its summary dict."""
    return build_automation(data).run(**kwargs)
