"""Apple-inspired theme for the Streamlit dashboard.

Adapted from the spec in docs/design/apple-DESIGN.md (VoltAgent's
awesome-design-md repo). Core principles:

- Single Action Blue (#0066cc) for every interactive element. No second
  brand colour.
- SF Pro Display + SF Pro Text with negative letter-spacing at display
  sizes ("Apple-tight" headlines).
- Pure white / parchment / near-black ink. Zero decorative gradients.
- Pill buttons (radius 9999px), card radius 18px ("lg" token).
- Hairline borders (#e0e0e0) — no shadows on chrome.
- Generous whitespace: 8px base, 80px section padding.

Streamlit's [theme] in config.toml covers only colours + base font. The
rest (typography, button shapes, hairlines) lives here as a CSS payload
injected once per page via `apply_theme()`.
"""

from __future__ import annotations

import streamlit as st


# --- Tokens (mirror docs/design/apple-DESIGN.md) ----------------------------

PRIMARY = "#0066cc"
PRIMARY_FOCUS = "#0071e3"
PRIMARY_ON_DARK = "#2997ff"
INK = "#1d1d1f"
INK_MUTED_80 = "#333333"
INK_MUTED_48 = "#7a7a7a"
CANVAS = "#ffffff"
PARCHMENT = "#f5f5f7"
PEARL = "#fafafc"
HAIRLINE = "#e0e0e0"
DIVIDER_SOFT = "#f0f0f0"
SURFACE_TILE_1 = "#272729"


_FONT_STACK_DISPLAY = (
    '"SF Pro Display", -apple-system, BlinkMacSystemFont, '
    '"Segoe UI Variable Display", "Segoe UI", system-ui, sans-serif'
)
_FONT_STACK_TEXT = (
    '"SF Pro Text", -apple-system, BlinkMacSystemFont, '
    '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif'
)


# --- CSS payload ------------------------------------------------------------

_CSS = f"""
<style>
/* === Root + body ====================================================== */
html, body, [class*="css"], .stApp {{
    font-family: {_FONT_STACK_TEXT};
    color: {INK};
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
    font-feature-settings: "ss01", "ss02";
}}

.stApp {{
    background: {CANVAS};
}}

/* === Typography ladder (matches apple-DESIGN.md) ====================== */
.stApp h1 {{
    font-family: {_FONT_STACK_DISPLAY};
    font-size: 40px;
    font-weight: 600;
    line-height: 1.10;
    letter-spacing: -0.28px;
    color: {INK};
    margin: 0 0 24px 0;
}}
.stApp h2 {{
    font-family: {_FONT_STACK_DISPLAY};
    font-size: 28px;
    font-weight: 600;
    line-height: 1.14;
    letter-spacing: -0.196px;
    color: {INK};
    margin: 48px 0 16px 0;
}}
.stApp h3 {{
    font-family: {_FONT_STACK_DISPLAY};
    font-size: 21px;
    font-weight: 600;
    line-height: 1.19;
    letter-spacing: -0.231px;
    color: {INK};
    margin: 32px 0 12px 0;
}}
.stApp h4 {{
    font-family: {_FONT_STACK_TEXT};
    font-size: 17px;
    font-weight: 600;
    line-height: 1.24;
    letter-spacing: -0.374px;
    color: {INK};
    margin: 24px 0 8px 0;
}}
.stApp p, .stApp li, .stApp label, .stApp .stMarkdown {{
    font-family: {_FONT_STACK_TEXT};
    font-size: 17px;
    font-weight: 400;
    line-height: 1.47;
    letter-spacing: -0.374px;
    color: {INK};
}}
.stApp small, .stApp .stCaption {{
    font-size: 14px;
    letter-spacing: -0.224px;
    color: {INK_MUTED_48};
}}

/* === Buttons — pill, single Action Blue =============================== */
.stApp .stButton > button,
.stApp .stDownloadButton > button,
.stApp .stFormSubmitButton > button {{
    font-family: {_FONT_STACK_TEXT};
    font-size: 17px;
    font-weight: 400;
    line-height: 1;
    letter-spacing: -0.374px;
    color: #ffffff;
    background: {PRIMARY};
    border: none;
    border-radius: 9999px;
    padding: 11px 22px;
    box-shadow: none;
    transition: transform 120ms ease, background 120ms ease;
}}
.stApp .stButton > button:hover,
.stApp .stDownloadButton > button:hover,
.stApp .stFormSubmitButton > button:hover {{
    background: {PRIMARY_FOCUS};
    color: #ffffff;
}}
.stApp .stButton > button:active,
.stApp .stDownloadButton > button:active,
.stApp .stFormSubmitButton > button:active {{
    transform: scale(0.95);
}}
.stApp .stButton > button:focus,
.stApp .stDownloadButton > button:focus,
.stApp .stFormSubmitButton > button:focus {{
    outline: 2px solid {PRIMARY_FOCUS};
    outline-offset: 2px;
    box-shadow: none;
}}
/* Secondary buttons inherit pill shape but a different fill */
.stApp button[kind="secondary"] {{
    background: {PEARL} !important;
    color: {PRIMARY} !important;
    border: 1px solid {HAIRLINE} !important;
}}

/* === Inputs (text, select, number) — hairline borders ================= */
.stApp .stTextInput input,
.stApp .stNumberInput input,
.stApp .stDateInput input,
.stApp .stSelectbox [data-baseweb="select"] > div,
.stApp .stMultiSelect [data-baseweb="select"] > div,
.stApp textarea {{
    border-radius: 8px !important;
    border: 1px solid {HAIRLINE} !important;
    background: {CANVAS} !important;
    color: {INK} !important;
    font-family: {_FONT_STACK_TEXT};
    font-size: 17px;
    box-shadow: none !important;
}}
.stApp .stTextInput input:focus,
.stApp .stNumberInput input:focus,
.stApp textarea:focus {{
    border-color: {PRIMARY} !important;
    outline: none !important;
}}

/* === Metrics (KPI tiles) — clean, no shadow =========================== */
.stApp [data-testid="stMetric"] {{
    background: {PARCHMENT};
    border-radius: 18px;
    padding: 24px;
    border: 1px solid {HAIRLINE};
    box-shadow: none;
}}
.stApp [data-testid="stMetricLabel"] {{
    font-family: {_FONT_STACK_TEXT};
    font-size: 14px;
    font-weight: 400;
    color: {INK_MUTED_48};
    letter-spacing: -0.224px;
    text-transform: none;
}}
.stApp [data-testid="stMetricValue"] {{
    font-family: {_FONT_STACK_DISPLAY};
    font-size: 34px;
    font-weight: 600;
    color: {INK};
    letter-spacing: -0.374px;
    line-height: 1.1;
    margin-top: 4px;
}}
.stApp [data-testid="stMetricDelta"] {{
    font-family: {_FONT_STACK_TEXT};
    font-size: 14px;
    color: {INK_MUTED_48};
}}

/* === DataFrame / table — hairline, no chrome ========================== */
.stApp [data-testid="stDataFrame"],
.stApp [data-testid="stTable"] {{
    border: 1px solid {HAIRLINE};
    border-radius: 18px;
    overflow: hidden;
}}
.stApp [data-testid="stDataFrame"] table thead tr th {{
    background: {PARCHMENT} !important;
    color: {INK_MUTED_80} !important;
    font-weight: 600;
    font-size: 14px;
    letter-spacing: -0.224px;
    border-bottom: 1px solid {HAIRLINE} !important;
}}

/* === Sidebar — parchment background =================================== */
section[data-testid="stSidebar"] {{
    background: {PARCHMENT};
    border-right: 1px solid {HAIRLINE};
}}
section[data-testid="stSidebar"] * {{
    color: {INK};
}}
section[data-testid="stSidebar"] .stRadio label,
section[data-testid="stSidebar"] a {{
    color: {INK} !important;
}}
section[data-testid="stSidebar"] a:hover {{
    color: {PRIMARY} !important;
}}

/* === Expander — clean card ============================================ */
.stApp [data-testid="stExpander"] {{
    border: 1px solid {HAIRLINE};
    border-radius: 18px;
    background: {CANVAS};
    box-shadow: none;
}}
.stApp [data-testid="stExpander"] summary {{
    padding: 16px 20px;
    font-family: {_FONT_STACK_TEXT};
    font-size: 17px;
    font-weight: 600;
    color: {INK};
}}

/* === Tabs ============================================================= */
.stApp [data-baseweb="tab-list"] {{
    border-bottom: 1px solid {HAIRLINE};
    gap: 24px;
}}
.stApp [data-baseweb="tab"] {{
    font-family: {_FONT_STACK_TEXT};
    font-size: 17px;
    color: {INK_MUTED_80};
    background: transparent !important;
    padding: 12px 0;
}}
.stApp [data-baseweb="tab"][aria-selected="true"] {{
    color: {PRIMARY} !important;
    border-bottom: 2px solid {PRIMARY} !important;
}}

/* === Divider — soft hairline ========================================== */
.stApp hr {{
    border: none;
    border-top: 1px solid {DIVIDER_SOFT};
    margin: 32px 0;
}}

/* === Links — Action Blue ============================================== */
.stApp a, .stApp a:visited {{
    color: {PRIMARY};
    text-decoration: none;
}}
.stApp a:hover {{
    text-decoration: underline;
}}

/* === Alerts (info / success / warning / error) — restrained =========== */
.stApp [data-testid="stAlert"] {{
    border-radius: 18px;
    border: 1px solid {HAIRLINE};
    box-shadow: none;
    background: {PARCHMENT};
}}

/* === Code blocks ====================================================== */
.stApp code, .stApp pre {{
    font-family: "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
    font-size: 14px;
    background: {PARCHMENT};
    border-radius: 8px;
    padding: 2px 6px;
}}
.stApp pre {{
    padding: 16px;
    border: 1px solid {HAIRLINE};
}}

/* === Page padding — Apple-style generous whitespace =================== */
.stApp .block-container {{
    padding-top: 48px;
    padding-bottom: 80px;
    max-width: 1440px;
}}

/* === Hide Streamlit chrome ============================================ */
#MainMenu {{ visibility: hidden; }}
footer {{ visibility: hidden; }}
header [data-testid="stToolbar"] {{
    background: transparent;
}}
</style>
"""


def apply_theme() -> None:
    """Inject the Apple-style CSS once per page.

    Streamlit re-runs the script top-to-bottom on every interaction; this
    function is idempotent — the browser just re-parses the same <style>
    block. Cheap enough that we don't bother gating with session_state.

    Call this at the very top of every page (after `st.set_page_config`
    but before any rendered content) so the rules are in scope when
    Streamlit lays out the widgets.
    """
    st.markdown(_CSS, unsafe_allow_html=True)
