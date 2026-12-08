"""Reusable Streamlit UI building blocks (cards, charts, badges).

All functions render into the current Streamlit context; none of them compute
statistics - they only present values handed in by :mod:`dashboard.data`.
"""

from __future__ import annotations

import html
import json

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as st_components

from dashboard.theme import CHART_SEQUENCE, COLORS

# Icon + accent-variant per status, used by the history/status tables.
_STATUS_STYLE = {
    "success": ("nova-pill--success", "●"),
    "failed": ("nova-pill--failed", "▲"),
    "needs_review": ("nova-pill--review", "◆"),
}


# --------------------------------------------------------------------------- #
# Static layout helpers
# --------------------------------------------------------------------------- #
def hero(title: str, subtitle: str, badge: str = "LIVE") -> None:
    """Render the gradient page header."""
    st.markdown(
        f"""
        <div class="nova-hero">
          <div>
            <p class="nova-hero__title">{html.escape(title)}</p>
            <p class="nova-hero__subtitle">{html.escape(subtitle)}</p>
          </div>
          <span class="nova-hero__badge">{html.escape(badge)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def section(title: str) -> None:
    """Render a gradient-bar section heading."""
    st.markdown(
        f"""
        <div class="nova-section">
          <span class="nova-section__bar"></span>
          <span class="nova-section__title">{html.escape(title)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def metric_card(
    label: str,
    value: str | int,
    *,
    hint: str = "",
    icon: str = "◆",
    variant: str = "",  # "", "green", "amber"
) -> None:
    """Render a single KPI card."""
    icon_class = "nova-card__icon"
    if variant == "green":
        icon_class += " nova-card__icon--green"
    elif variant == "amber":
        icon_class += " nova-card__icon--amber"

    st.markdown(
        f"""
        <div class="nova-card">
          <div class="nova-card__top">
            <p class="nova-card__label">{html.escape(label)}</p>
            <span class="{icon_class}">{html.escape(icon)}</span>
          </div>
          <p class="nova-card__value">{html.escape(str(value))}</p>
          <p class="nova-card__hint">{html.escape(hint)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_pill(status: str) -> str:
    """Return the HTML for a coloured status pill."""
    css, glyph = _STATUS_STYLE.get(status, ("nova-pill--review", "◆"))
    label = (status or "unknown").replace("_", " ").title()
    return f'<span class="nova-pill {css}">{glyph} {html.escape(label)}</span>'


def footer(text: str) -> None:
    st.markdown(f'<p class="nova-footer">{html.escape(text)}</p>', unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Links, voice alerts and job cards (v5)
# --------------------------------------------------------------------------- #
def open_in_chrome(url: str) -> bool:
    """Open a URL in Google Chrome on Windows (best-effort, testable)."""
    import os
    import subprocess
    import webbrowser

    url = (url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
    for name in ("chrome", "google-chrome", "chrome-windows"):
        try:
            browser = webbrowser.get(name)
            opened = browser.open(url, new=2)
            if opened:
                return True
        except Exception:
            pass
    candidates = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                subprocess.Popen([path, url])  # noqa: S603,S607
                return True
            except Exception:
                continue
    try:
        return bool(webbrowser.open(url, new=2))
    except Exception:
        return False


def job_link_button(
    url: str | None,
    *,
    label: str = "🔗 Open Job Link",
    key: str | None = None,
    help: str | None = None,
    title: str | None = None,
    company: str | None = None,
    description: str | None = None,
    allow_search_fallback: bool = True,
    prefer_chrome: bool = False,
) -> bool:
    """Render a real clickable link button; returns ``False`` when no direct URL."""
    from core.url_utils import google_search_url, resolve_job_url

    target = resolve_job_url(url=url, description=description, title=title, company=company)
    button_key = key or f"open_{abs(hash((target, title, company, label))) }"
    if not target:
        st.warning("Direct job link unavailable")
        if allow_search_fallback:
            fallback = google_search_url(title=title, company=company)
            st.caption("Search fallback (not the original job posting):")
            st.link_button("🔍 Search Fallback (Google)", fallback, use_container_width=True)
            if st.button("🌐 Open Search Fallback in Browser", key=f"{button_key}_browser", use_container_width=True):
                opened = open_in_chrome(fallback) if prefer_chrome else __import__('webbrowser').open(fallback)
                if opened:
                    st.caption("Opened search fallback in your default browser.")
            st.markdown(
                f'<a href="{html.escape(fallback, quote=True)}" target="_blank" rel="noopener noreferrer">🔍 Open search fallback in new tab (backup)</a>',
                unsafe_allow_html=True,
            )
            st.caption(fallback)
        return False

    st.caption("Direct job link:")
    st.link_button(label, target, use_container_width=True, help=help)
    browser_label = "🌐 Open Link in Chrome" if prefer_chrome else "🌐 Open in Browser"
    if st.button(browser_label, key=f"{button_key}_browser", use_container_width=True):
        try:
            opened = open_in_chrome(target) if prefer_chrome else __import__('webbrowser').open(target)
            if opened:
                st.caption("Opened in Google Chrome." if prefer_chrome else "Opened in your default browser.")
            else:
                st.warning("Browser did not accept the open request. Use the backup link below.")
        except Exception as exc:  # noqa: BLE001
            st.error(f"Could not open browser: {exc}")
    st.markdown(
        f'<a href="{html.escape(target, quote=True)}" target="_blank" rel="noopener noreferrer">🔗 Open direct link in new tab (backup)</a>',
        unsafe_allow_html=True,
    )
    st.caption(target)
    return True


def speak(
    text: str,
    *,
    key: str = "nova_voice",
    lang: str = "en-US",
    rate: float = 1.0,
) -> None:
    """Read ``text`` aloud in the browser with the Web Speech API.

    Streamlit cannot play audio server-side, so a tiny hidden component calls
    ``window.speechSynthesis``. The script is wrapped in ``try/catch`` so a
    browser without speech support simply stays silent.
    """
    payload = json.dumps(text or "")
    lang_payload = json.dumps(lang or "en-US")
    key_comment = html.escape(str(key or "nova_voice"), quote=True)
    st_components.html(
        f"""
        <!-- {key_comment} -->
        <script>
        (function() {{
          try {{
            var synth = (window.parent && window.parent.speechSynthesis)
                        || window.speechSynthesis;
            if (!synth || !window.SpeechSynthesisUtterance) return;
            var utterance = new SpeechSynthesisUtterance({payload});
            utterance.lang = {lang_payload};
            utterance.rate = {float(rate)};
            synth.cancel();
            synth.speak(utterance);
          }} catch (err) {{ /* voice is best-effort only */ }}
        }})();
        </script>
        """,
        height=0,
    )


def voice_alert_for_notifications(
    notifications,
    *,
    enabled: bool = True,
    key_prefix: str = "nova_voice",
    lang: str = "en-US",
) -> str | None:
    """Speak the newest unread auto-apply / review notification once.

    Returns the spoken text (or ``None``). The last spoken notification id is
    remembered in ``st.session_state`` so reruns never repeat the same alert.
    """
    if not enabled or not notifications:
        return None

    wanted = {"auto_apply", "approval", "manual_apply", "application", "interview", "response"}
    newest = next(
        (
            note
            for note in notifications
            if getattr(note, "category", "") in wanted
            and not getattr(note, "is_read", False)
        ),
        None,
    )
    if newest is None:
        return None

    state_key = f"{key_prefix}_last_spoken"
    if st.session_state.get(state_key) == newest.id:
        return None
    st.session_state[state_key] = newest.id
    speak(newest.description or newest.title, key=f"{key_prefix}_{newest.id}", lang=lang)
    return newest.description or newest.title



def danger_zone(
    title: str,
    description: str,
    *,
    button_label: str,
    key: str,
    confirm_label: str = "Yes, I understand this cannot be undone",
) -> bool:
    """Render a collapsed destructive-action panel.

    The action button stays disabled until the user ticks the confirmation
    checkbox, so a stray click can never wipe stored data. Returns ``True`` on
    the frame where the confirmed button was pressed.
    """
    with st.expander(f"⚠ {title}", expanded=False):
        st.warning(description, icon="⚠")
        confirmed = st.checkbox(confirm_label, key=f"{key}_confirm")
        return st.button(
            button_label,
            key=f"{key}_button",
            disabled=not confirmed,
        )


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #
def _base_altair_config() -> dict:
    return {
        "background": "transparent",
        "view": {"stroke": "transparent"},
        "axis": {
            "labelColor": COLORS["text_muted"],
            "titleColor": COLORS["text_muted"],
            "gridColor": COLORS["border"],
            "domainColor": COLORS["border"],
        },
        "legend": {"labelColor": COLORS["text_muted"], "titleColor": COLORS["text_muted"]},
    }


def donut_chart(data: dict[str, int], *, title: str = "", center_label: str = "Total") -> None:
    """Render a donut chart from a ``{category: count}`` mapping."""
    if not data or sum(data.values()) == 0:
        _empty_chart("No data yet")
        return

    frame = pd.DataFrame({"category": list(data.keys()), "count": list(data.values())})
    total = int(frame["count"].sum())

    chart = (
        alt.Chart(frame)
        .mark_arc(innerRadius=60, outerRadius=95, padAngle=0.02)
        .encode(
            theta=alt.Theta("count:Q", stack=True),
            color=alt.Color(
                "category:N",
                scale=alt.Scale(range=list(CHART_SEQUENCE)),
                legend=alt.Legend(title=None, orient="bottom"),
            ),
            tooltip=["category:N", "count:Q"],
        )
        .properties(height=260, title=title or None)
    )
    text = (
        alt.Chart(pd.DataFrame({"text": [f"{total}"]}))
        .mark_text(size=30, fontWeight="bold", color=COLORS["text"], dy=-2)
        .encode(text="text:N")
    )
    sub = (
        alt.Chart(pd.DataFrame({"text": [center_label]}))
        .mark_text(size=12, color=COLORS["text_muted"], dy=20)
        .encode(text="text:N")
    )
    st.altair_chart(
        (chart + text + sub).configure(**{**_base_altair_config(), "title": {"color": COLORS["text"]}}),
        use_container_width=True,
    )


def bar_chart(data: dict[str, int], *, title: str = "", horizontal: bool = False) -> None:
    """Render a styled bar chart from a ``{category: count}`` mapping."""
    if not data or sum(data.values()) == 0:
        _empty_chart("No data yet")
        return

    frame = pd.DataFrame({"category": list(data.keys()), "count": list(data.values())})
    if horizontal:
        chart = (
            alt.Chart(frame)
            .mark_bar(cornerRadius=6, color=COLORS["primary"])
            .encode(
                y=alt.Y("category:N", sort="-x", title=None),
                x=alt.X("count:Q", title=None),
                tooltip=["category:N", "count:Q"],
            )
            .properties(height=max(220, 34 * len(frame)), title=title or None)
        )
    else:
        chart = (
            alt.Chart(frame)
            .mark_bar(cornerRadius=6)
            .encode(
                x=alt.X("category:N", sort="-y", title=None),
                y=alt.Y("count:Q", title=None),
                color=alt.Color("category:N", scale=alt.Scale(range=list(CHART_SEQUENCE)), legend=None),
                tooltip=["category:N", "count:Q"],
            )
            .properties(height=280, title=title or None)
        )
    st.altair_chart(
        chart.configure(**{**_base_altair_config(), "title": {"color": COLORS["text"]}}),
        use_container_width=True,
    )


def timeline_chart(frame: pd.DataFrame, *, title: str = "") -> None:
    """Render a jobs-collected-over-time line chart.

    ``frame`` must contain ``date`` and ``count`` columns.
    """
    if frame is None or frame.empty:
        _empty_chart("No jobs collected yet")
        return

    chart = (
        alt.Chart(frame)
        .mark_area(
            line={"color": COLORS["success"]},
            color=alt.Gradient(
                gradient="linear",
                stops=[
                    alt.GradientStop(color="rgba(34,197,94,0.0)", offset=0),
                    alt.GradientStop(color="rgba(34,197,94,0.35)", offset=1),
                ],
                x1=1, x2=1, y1=1, y2=0,
            ),
            interpolate="monotone",
        )
        .encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("count:Q", title=None),
            tooltip=[alt.Tooltip("date:T", title="Date"), alt.Tooltip("count:Q", title="Jobs")],
        )
        .properties(height=260, title=title or None)
    )
    st.altair_chart(
        chart.configure(**{**_base_altair_config(), "title": {"color": COLORS["text"]}}),
        use_container_width=True,
    )


def _empty_chart(message: str) -> None:
    st.markdown(
        f'<div class="nova-card" style="text-align:center;padding:3rem 1rem;color:{COLORS["text_muted"]};">'
        f'{html.escape(message)}</div>',
        unsafe_allow_html=True,
    )
