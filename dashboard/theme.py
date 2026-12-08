"""Visual theme for the NOVA dashboard.

A single source of truth for the colour palette and the custom CSS injected
into Streamlit. Keeping it in one module guarantees consistent styling across
every page (cards, tables, charts, typography, spacing).
"""

from __future__ import annotations

# --------------------------------------------------------------------------- #
# Palette - modern dark navy with professional blue + green accents.
# --------------------------------------------------------------------------- #
COLORS: dict[str, str] = {
    "bg": "#0A0F1E",          # page background (deep navy)
    "surface": "#111A2E",     # cards / panels
    "surface_alt": "#16223B",  # hover / secondary panels
    "border": "#233150",      # separators
    "text": "#E6EDF7",        # primary text
    "text_muted": "#93A4C4",  # secondary text
    "primary": "#3B82F6",     # professional blue
    "primary_dark": "#2563EB",
    "success": "#22C55E",     # green accent
    "success_dark": "#16A34A",
    "warning": "#F59E0B",
    "danger": "#EF4444",
    "info": "#38BDF8",
}

# Ordered colours used by charts.
CHART_SEQUENCE: tuple[str, ...] = (
    COLORS["primary"],
    COLORS["success"],
    COLORS["info"],
    COLORS["warning"],
    "#A78BFA",
)

FONT_STACK = (
    "'Inter', 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', "
    "Arial, sans-serif"
)


def build_css() -> str:
    """Return the custom CSS that skins the Streamlit app."""
    c = COLORS
    return f"""
<style>
  :root {{
    --nova-bg: {c['bg']};
    --nova-surface: {c['surface']};
    --nova-surface-alt: {c['surface_alt']};
    --nova-border: {c['border']};
    --nova-text: {c['text']};
    --nova-text-muted: {c['text_muted']};
    --nova-primary: {c['primary']};
    --nova-success: {c['success']};
  }}

  html, body, [class*="css"] {{
    font-family: {FONT_STACK};
  }}

  /* --- App background --- */
  .stApp {{
    background:
      radial-gradient(1200px 600px at 15% -10%, rgba(59,130,246,0.12), transparent 60%),
      radial-gradient(900px 500px at 100% 0%, rgba(34,197,94,0.10), transparent 55%),
      var(--nova-bg);
    color: var(--nova-text);
  }}

  /* --- Sidebar --- */
  section[data-testid="stSidebar"] {{
    background: linear-gradient(180deg, #0C1425 0%, #0A0F1E 100%);
    border-right: 1px solid var(--nova-border);
  }}
  section[data-testid="stSidebar"] * {{
    color: var(--nova-text);
  }}

  /* --- Headings / text --- */
  h1, h2, h3, h4 {{ color: var(--nova-text); letter-spacing: -0.01em; }}
  p, span, label, li {{ color: var(--nova-text); }}
  .nova-muted {{ color: var(--nova-text-muted) !important; }}

  /* --- Hero header --- */
  .nova-hero {{
    display: flex; align-items: center; justify-content: space-between;
    gap: 1rem; padding: 1.25rem 1.5rem; margin-bottom: 1.25rem;
    background: linear-gradient(120deg, rgba(59,130,246,0.18), rgba(34,197,94,0.12));
    border: 1px solid var(--nova-border);
    border-radius: 18px;
  }}
  .nova-hero__title {{
    font-size: 1.6rem; font-weight: 800; margin: 0;
    background: linear-gradient(90deg, #E6EDF7, #93C5FD);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
  }}
  .nova-hero__subtitle {{ margin: 0.2rem 0 0; color: var(--nova-text-muted); font-size: 0.9rem; }}
  .nova-hero__badge {{
    font-size: 0.72rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
    padding: 0.35rem 0.75rem; border-radius: 999px;
    color: {c['success']}; background: rgba(34,197,94,0.12);
    border: 1px solid rgba(34,197,94,0.35); white-space: nowrap;
  }}

  /* --- Metric cards --- */
  .nova-card {{
    background: linear-gradient(160deg, var(--nova-surface), var(--nova-surface-alt));
    border: 1px solid var(--nova-border);
    border-radius: 16px;
    padding: 1.1rem 1.2rem;
    box-shadow: 0 10px 30px rgba(0,0,0,0.28);
    height: 100%;
    transition: transform 0.15s ease, border-color 0.15s ease;
  }}
  .nova-card:hover {{ transform: translateY(-2px); border-color: rgba(59,130,246,0.55); }}
  .nova-card__top {{ display: flex; align-items: center; justify-content: space-between; }}
  .nova-card__label {{
    font-size: 0.76rem; font-weight: 600; letter-spacing: 0.06em;
    text-transform: uppercase; color: var(--nova-text-muted); margin: 0;
  }}
  .nova-card__icon {{
    width: 38px; height: 38px; border-radius: 11px; display: grid; place-items: center;
    font-size: 1.05rem; background: rgba(59,130,246,0.14); color: {c['primary']};
  }}
  .nova-card__icon--green {{ background: rgba(34,197,94,0.14); color: {c['success']}; }}
  .nova-card__icon--amber {{ background: rgba(245,158,11,0.14); color: {c['warning']}; }}
  .nova-card__value {{ font-size: 2.05rem; font-weight: 800; margin: 0.5rem 0 0; line-height: 1; }}
  .nova-card__hint {{ font-size: 0.78rem; color: var(--nova-text-muted); margin-top: 0.35rem; }}

  /* --- Section titles --- */
  .nova-section {{
    display: flex; align-items: center; gap: 0.6rem;
    margin: 1.4rem 0 0.6rem;
  }}
  .nova-section__bar {{
    width: 4px; height: 20px; border-radius: 3px;
    background: linear-gradient(180deg, {c['primary']}, {c['success']});
  }}
  .nova-section__title {{ font-size: 1.05rem; font-weight: 700; margin: 0; }}

  /* --- Master monitoring control --- */
  .nova-master {{
    background: linear-gradient(150deg, var(--nova-surface), var(--nova-surface-alt));
    border: 1px solid var(--nova-border);
    border-radius: 14px;
    padding: 0.85rem 1rem;
    margin-bottom: 0.6rem;
  }}
  .nova-master--large {{ padding: 1.1rem 1.25rem; }}
  .nova-master__label {{
    font-size: 0.7rem; font-weight: 700; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--nova-text-muted);
  }}
  .nova-master__state {{ font-size: 1.1rem; font-weight: 800; margin-top: 0.25rem; }}
  .nova-master--large .nova-master__state {{ font-size: 1.5rem; }}
  .nova-master__hint {{ font-size: 0.78rem; color: var(--nova-text-muted); margin-top: 0.2rem; }}

  /* --- Status pills --- */
  .nova-pill {{
    display: inline-block; padding: 0.14rem 0.6rem; border-radius: 999px;
    font-size: 0.74rem; font-weight: 700; letter-spacing: 0.02em;
  }}
  .nova-pill--success {{ background: rgba(34,197,94,0.16); color: {c['success']}; }}
  .nova-pill--failed {{ background: rgba(239,68,68,0.16); color: {c['danger']}; }}
  .nova-pill--review {{ background: rgba(245,158,11,0.16); color: {c['warning']}; }}

  /* --- Streamlit widget polish --- */
  div[data-testid="stMetricValue"] {{ color: var(--nova-text); }}
  .stButton > button {{
    border-radius: 10px; border: 1px solid var(--nova-border);
    font-weight: 600; transition: all 0.15s ease;
  }}
  .stButton > button[kind="primary"] {{
    background: linear-gradient(90deg, {c['primary_dark']}, {c['primary']});
    border: none; color: white;
  }}
  .stButton > button[kind="primary"]:hover {{ filter: brightness(1.08); }}
  div[data-testid="stDataFrame"] {{ border-radius: 12px; overflow: hidden; border: 1px solid var(--nova-border); }}
  .stTextInput input, .stSelectbox div[data-baseweb="select"], .stMultiSelect div[data-baseweb="select"] {{
    background-color: var(--nova-surface) !important; border-radius: 9px;
  }}
  hr {{ border-color: var(--nova-border); }}
  .nova-footer {{ color: var(--nova-text-muted); font-size: 0.78rem; text-align: center; margin-top: 2rem; }}
</style>
"""
