"""Accessible, responsive visual theme for the HeronIDP Client UI."""
import streamlit as st

CSS = r"""<style>
:root {
  --heron-navy:#102b46; --heron-green:#7fb52a; --heron-green-dark:#527d19;
  --heron-ink:#172536; --heron-muted:#5d6b78; --heron-bg:#f3f6f9;
  --heron-line:#dce4eb; --heron-card:#ffffff;
}
html, body, [data-testid="stAppViewContainer"] {
  background:var(--heron-bg); color:var(--heron-ink);
  font-family:Inter,"Segoe UI",Arial,sans-serif;
  font-size:16px !important;
}
/* Streamlit's default centered canvas was constraining the dashboard. */
section.main > div.block-container,
[data-testid="stAppViewBlockContainer"],
.block-container {
  width:calc(100% - 3rem) !important;
  max-width:1720px !important;
  padding:2rem clamp(1rem,2.2vw,2.5rem) 4rem !important;
  margin-left:auto !important; margin-right:auto !important;
}
[data-testid="stHeader"] { background:rgba(243,246,249,.94); }
[data-testid="stSidebar"] {
  background:#fff; border-right:1px solid var(--heron-line);
  min-width:250px !important; width:250px !important;
}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { font-size:15px !important; }
[data-testid="stSidebar"] button { min-height:2.65rem; font-size:15px !important; }
.stApp p, .stApp li, .stApp label, .stApp input, .stApp button,
.stApp [data-testid="stCaptionContainer"] {
  font-size:15px;
}
.stApp [data-testid="stCaptionContainer"] { color:var(--heron-muted); }
.stApp h1 { font-size:clamp(1.9rem,2.3vw,2.5rem) !important; line-height:1.2; color:var(--heron-navy); }
.stApp h2 { font-size:1.55rem !important; color:var(--heron-navy); }
.stApp h3 { font-size:1.2rem !important; color:var(--heron-ink); }
[data-testid="stMetric"] { background:#fff; border:1px solid var(--heron-line); border-radius:14px; padding:1rem 1.1rem; }
[data-testid="stMetricLabel"] { font-size:14px !important; }
[data-testid="stMetricValue"] { font-size:2rem !important; font-weight:750; }
.stApp button:focus-visible { outline:3px solid #3978b8; outline-offset:2px; }
@media(max-width:900px) {
  section.main > div.block-container, [data-testid="stAppViewBlockContainer"], .block-container {
    width:100% !important; padding:1.25rem 1rem 2.5rem !important;
  }
}
@media(max-width:600px) {
  [data-testid="stSidebar"] { min-width:unset !important; width:unset !important; }
  .stApp h1 { font-size:1.7rem !important; }
}
</style>"""

def apply_theme() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
