import streamlit as st


def apply_theme():
    st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    :root {
        --navy: #123B72;
        --blue: #1769E0;
        --bright: #258AF5;
        --cyan: #35B9F2;
        --page: #F3F7FD;
        --text: #102744;
        --muted: #536C88;
        --border: #DCE8F6;
    }

    html, body, [class*="css"] {
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
        font-size: 17px !important;
    }

    .stApp {
        background:
            radial-gradient(ellipse at 90% 0%, #E4F2FF 0%, transparent 32%),
            linear-gradient(135deg, #F8FBFF, #EDF4FC) !important;
        color: var(--text) !important;
    }

    [data-testid="stHeader"] {
        background: transparent;
    }

    .block-container {
        max-width: 1450px;
        padding: 2rem 3rem 4rem;
    }

    /* Headings */
    h1, h2, h3, h4 {
        font-family: 'Plus Jakarta Sans', sans-serif !important;
        color: #10243B !important;
        font-weight: 800 !important;
        letter-spacing: -0.7px !important;
    }

    h1 { font-size: 42px !important; }
    h2 { font-size: 30px !important; }
    h3 { font-size: 24px !important; }
    h4 { font-size: 21px !important; }

    p, label, .stMarkdown {
        font-size: 17px !important;
        line-height: 1.7 !important;
    }

    /* Horizontal navigation */
    [data-testid="stNavigation"] {
        background: linear-gradient(105deg, #123B72, #1769E0, #258AF5) !important;
        padding: 13px 18px !important;
        border-radius: 13px !important;
        box-shadow: 0 7px 22px rgba(23,105,224,.23) !important;
        margin: 8px 0 28px !important;
    }

    [data-testid="stNavigation"] a {
        color: #FFFFFF !important;
        font-size: 16px !important;
        font-weight: 700 !important;
        border-radius: 9px !important;
        padding: 11px 13px !important;
    }

    [data-testid="stNavigation"] a[aria-current="page"] {
        background: #FFFFFF !important;
        color: #1769E0 !important;
    }

    [data-testid="stNavigation"] a:hover {
        background: rgba(255,255,255,.18) !important;
        color: #FFFFFF !important;
    }

    /* Page header */
    .hero-label {
        color: #1769E0 !important;
        font-size: 14px !important;
        font-weight: 800 !important;
        letter-spacing: 2px;
        margin-bottom: 12px;
    }

    .hero-description {
        color: #536C88 !important;
        font-size: 19px !important;
        margin: 8px 0 30px;
        line-height: 1.7;
    }

    /* Cards */
    [data-testid="stVerticalBlockBorderWrapper"] {
        background: #FFFFFF !important;
        border: 1px solid #DCE8F6 !important;
        border-radius: 17px !important;
        box-shadow: 0 5px 22px rgba(31,75,130,.07) !important;
    }

    /* Metrics */
    [data-testid="stMetric"] {
        background: linear-gradient(145deg, #FFFFFF, #F6FAFF) !important;
        border: 1px solid #DCE8F6 !important;
        border-radius: 17px !important;
        padding: 23px !important;
        box-shadow: 0 5px 18px rgba(31,75,130,.07) !important;
    }

    [data-testid="stMetricValue"] {
        color: #1769E0 !important;
        font-size: 40px !important;
        font-weight: 800 !important;
    }

    [data-testid="stMetricLabel"] {
        color: #536C88 !important;
        font-size: 16px !important;
        font-weight: 700 !important;
    }

    /* Buttons */
    .stButton > button {
        background: linear-gradient(105deg, #1769E0, #258AF5) !important;
        color: white !important;
        border: none !important;
        border-radius: 10px !important;
        min-height: 48px;
        font-size: 16px !important;
        font-weight: 800 !important;
        box-shadow: 0 5px 13px rgba(23,105,224,.22) !important;
    }

    .stButton > button:hover {
        background: #1054BD !important;
        transform: translateY(-2px);
    }

    .stDownloadButton > button {
        background: #E8F2FF !important;
        color: #145FC5 !important;
        border: 1px solid #BFD9FA !important;
        border-radius: 10px !important;
        font-size: 16px !important;
        font-weight: 700 !important;
    }

    /* Inputs */
    div[data-baseweb="select"] > div,
    div[data-baseweb="input"] > div,
    div[data-baseweb="textarea"] > div {
        border-color: #C6D9F1 !important;
        border-radius: 10px !important;
        background: #FFFFFF !important;
        min-height: 46px;
    }

    input, textarea {
        font-size: 17px !important;
    }

    /* Tabs */
    div[data-baseweb="tab-list"] {
        gap: 15px;
        border-bottom: 1px solid var(--border);
    }

    button[data-baseweb="tab"] {
        font-size: 16px !important;
        font-weight: 700 !important;
        color: var(--muted) !important;
    }

    button[data-baseweb="tab"][aria-selected="true"] {
        color: var(--blue) !important;
        border-bottom-color: var(--blue) !important;
    }

    /* Tables */
    [data-testid="stDataFrame"] {
        border: 1px solid #DCE8F6 !important;
        border-radius: 13px !important;
        overflow: hidden;
    }

    /* Sidebar fallback */
    [data-testid="stSidebar"] {
        background: #FFFFFF !important;
        border-right: 1px solid var(--border);
    }

    /* Responsive */
    @media (max-width: 768px) {
        .block-container {
            padding: 1rem;
        }

        h1 { font-size: 30px !important; }
        h2 { font-size: 25px !important; }

        [data-testid="stMetricValue"] {
            font-size: 30px !important;
        }
    }
    </style>
    """, unsafe_allow_html=True)


def page_header(section, title, description):
    st.markdown(
        f'<div class="hero-label">{section}</div>'
        f'<h1>{title}</h1>'
        f'<div class="hero-description">{description}</div>',
        unsafe_allow_html=True,
    )
