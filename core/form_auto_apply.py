"""Automated web-form job application runner (best-effort).

This module uses Playwright when available. It is intentionally conservative:
- fills obvious fields (name/email/phone/city/LinkedIn/GitHub/cover letter)
- uploads CV when a file input is present
- clicks a submit/apply button only when a form is detected
- never bypasses CAPTCHA/login/2FA; returns a manual fallback reason instead

The caller must decide when to run it (e.g. 80%+ match with no email but a valid
application URL).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config.logging_config import get_logger

logger = get_logger("nova.form_auto_apply")


@dataclass
class FormApplyResult:
    ok: bool = False
    status: str = "manual_required"  # applied|manual_required|failed
    reason: str = ""
    url: str = ""
    filled_fields: list[str] = field(default_factory=list)
    submitted: bool = False


def _has_playwright() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def apply_via_form(
    *,
    url: str,
    cv_path: str | Path | None,
    profile: dict[str, Any],
    cover_letter: str = "",
    headless: bool = True,
    timeout_ms: int = 30000,
) -> FormApplyResult:
    """Try to fill and submit a standard job application form."""
    target = (url or "").strip()
    if not (target.startswith("http://") or target.startswith("https://")):
        return FormApplyResult(ok=False, status="manual_required", reason="No valid job link available.", url=target)

    if not _has_playwright():
        return FormApplyResult(
            ok=False,
            status="manual_required",
            reason="Playwright is not installed. Install playwright to enable web-form auto-apply.",
            url=target,
        )

    cv = Path(cv_path) if cv_path else None
    if cv is not None and not cv.exists():
        cv = None

    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except Exception as exc:
        return FormApplyResult(ok=False, status="manual_required", reason=f"Playwright unavailable: {exc}", url=target)

    filled: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless)
            context = browser.new_context()
            page = context.new_page()
            page.goto(target, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(1500)

            # Basic bot/login/captcha guards.
            content = page.content().lower()
            if any(token in content for token in ("captcha", "recaptcha", "hcaptcha", "cloudflare", "verify you are human")):
                context.close(); browser.close()
                return FormApplyResult(False, "manual_required", "CAPTCHA/bot protection detected; manual apply required.", target, filled)
            if "sign in" in content and "password" in content and "apply" not in content:
                context.close(); browser.close()
                return FormApplyResult(False, "manual_required", "Login required before applying; manual apply required.", target, filled)

            def fill_if(selector: str, value: str, label: str) -> None:
                if not value:
                    return
                try:
                    loc = page.locator(selector)
                    if loc.count() > 0:
                        loc.first.fill(value, timeout=2000)
                        filled.append(label)
                except Exception:
                    pass

            name = str(profile.get("name") or "")
            email = str(profile.get("email") or "")
            phone = str(profile.get("phone") or "")
            city = str(profile.get("city") or profile.get("location") or "")
            linkedin = str(profile.get("linkedin") or "")
            github = str(profile.get("github") or "")

            # Common selectors / names
            fill_if("input[name*='name' i], input[placeholder*='name' i]", name, "name")
            fill_if("input[type='email'], input[name*='email' i], input[placeholder*='email' i]", email, "email")
            fill_if("input[type='tel'], input[name*='phone' i], input[placeholder*='phone' i]", phone, "phone")
            fill_if("input[name*='location' i], input[name*='city' i], input[placeholder*='city' i]", city, "city")
            fill_if("input[name*='linkedin' i], input[placeholder*='linkedin' i]", linkedin, "linkedin")
            fill_if("input[name*='github' i], input[placeholder*='github' i]", github, "github")

            # Cover letter / summary
            if cover_letter:
                for sel in ["textarea[name*='cover' i]", "textarea[placeholder*='cover' i]", "textarea[name*='message' i]", "textarea"]:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0:
                            loc.first.fill(cover_letter[:8000], timeout=2000)
                            filled.append("cover_letter")
                            break
                    except Exception:
                        continue

            # CV upload
            if cv is not None:
                for sel in ["input[type='file'][name*='resume' i]", "input[type='file'][name*='cv' i]", "input[type='file']"]:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0:
                            loc.first.set_input_files(str(cv), timeout=3000)
                            filled.append("cv_upload")
                            break
                    except Exception:
                        continue

            # Submit (best-effort; only if we actually filled something)
            submitted = False
            if filled:
                for sel in [
                    "button[type='submit']",
                    "input[type='submit']",
                    "button:has-text('Submit application')",
                    "button:has-text('Submit')",
                    "button:has-text('Apply')",
                ]:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0 and loc.first.is_visible():
                            loc.first.click(timeout=3000)
                            page.wait_for_timeout(2000)
                            submitted = True
                            break
                    except Exception:
                        continue

            context.close()
            browser.close()

            if submitted:
                return FormApplyResult(True, "applied", "Application form submitted (best-effort).", target, filled, True)
            if filled:
                return FormApplyResult(False, "manual_required", "Form fields were filled but submit was not confirmed. Please review and submit manually.", target, filled, False)
            return FormApplyResult(False, "manual_required", "No supported application form fields detected; manual apply required.", target, filled, False)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Form auto-apply failed for %s: %s", target, exc)
        return FormApplyResult(False, "failed", f"Web form auto-apply failed: {exc}", target, filled, False)
