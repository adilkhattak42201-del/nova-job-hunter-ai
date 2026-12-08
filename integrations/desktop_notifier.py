"""Windows desktop toast notifications for NOVA (best-effort).

The notifier is deliberately defensive:
- It never raises into the caller (auto-apply/monitor must keep running).
- It prefers ``windows-toasts`` / ``plyer`` when installed, then falls back to a
  PowerShell BurntToast-style XML toast via ``powershell.exe``.
- Clicking the toast opens the local NOVA dashboard URL.

No notification is sent when desktop alerts are disabled in settings.
"""

from __future__ import annotations

import html
import subprocess
import sys
from shutil import which

from config.logging_config import get_logger

logger = get_logger("nova.desktop_notify")


def _ps_quote(value: str) -> str:
    """Escape a string for a single-quoted PowerShell literal."""
    return (value or "").replace("'", "''")


def _send_powershell(*, title: str, message: str, url: str) -> bool:
    """Show a Windows toast via PowerShell (Windows 10/11)."""
    if sys.platform != "win32":
        return False
    shell = which("powershell") or which("powershell.exe")
    if not shell:
        return False

    safe_title = html.escape(title or "NOVA Job Hunter")
    safe_message = html.escape(message or "")
    safe_url = html.escape((url or "http://localhost:8501").strip(), quote=True)

    # Toast XML with an activation launch URL (opens the dashboard on click).
    toast_xml = f"""
<toast activationType="protocol" launch="{safe_url}">
  <visual>
    <binding template="ToastGeneric">
      <text>{safe_title}</text>
      <text>{safe_message}</text>
    </binding>
  </visual>
  <audio src="ms-winsoundevent:Notification.Default" />
</toast>
""".strip()

    script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('{_ps_quote(toast_xml)}')
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('NOVA Job Hunter AI')
$notifier.Show($toast)
""".strip()

    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[:300]
        raise RuntimeError(detail or f"PowerShell toast failed ({result.returncode})")
    return True


def _send_windows_toasts(*, title: str, message: str, url: str) -> bool:
    try:
        from windows_toasts import Toast, WindowsToaster  # type: ignore
    except Exception:
        return False

    toaster = WindowsToaster("NOVA Job Hunter AI")
    toast = Toast()
    toast.text_fields = [title or "NOVA Job Hunter", message or ""]
    launch = (url or "http://localhost:8501").strip()
    if launch:
        try:
            toast.launch_action = launch
        except Exception:
            pass
    toaster.show_toast(toast)
    return True


def _send_plyer(*, title: str, message: str) -> bool:
    try:
        from plyer import notification  # type: ignore
    except Exception:
        return False
    notification.notify(title=title or "NOVA Job Hunter", message=message or "", app_name="NOVA Job Hunter AI", timeout=8)
    return True


def send_desktop_notification(
    *,
    title: str,
    message: str,
    url: str = "http://localhost:8501",
    enabled: bool = True,
) -> bool:
    """Show a desktop toast. Returns ``True`` if a backend handled it."""
    if not enabled:
        return False

    title = (title or "NOVA Job Hunter").strip()
    message = (message or "").strip() or "New job update."
    url = (url or "http://localhost:8501").strip()

    for backend in (
        lambda: _send_windows_toasts(title=title, message=message, url=url),
        lambda: _send_plyer(title=title, message=message),
        lambda: _send_powershell(title=title, message=message, url=url),
    ):
        try:
            if backend():
                return True
        except Exception as exc:  # noqa: BLE001
            logger.info("Desktop notification backend failed: %s", exc)
            continue

    logger.info("No desktop notification backend available.")
    return False
