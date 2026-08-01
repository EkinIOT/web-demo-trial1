"""components/theme.py — tema visual TobaAI (biru + teal).

Menyuntikkan CSS agar nuansa app sesuai materi TobaAI: latar terang, aksen biru
(#1E6FE0) & teal (#12B5A5), kartu lembut, sudut membulat. Dipanggil sekali di app.py
sebelum konten. Tak mengubah logika apa pun.
"""
from __future__ import annotations

import streamlit as st

# palet TobaAI
PRIMARY = "#1E6FE0"     # biru
TEAL = "#12B5A5"        # teal aksen
INK = "#0F2233"         # teks gelap
BG = "#F4F8FF"          # latar terang kebiruan
CARD = "#FFFFFF"


def inject() -> None:
    """Suntik CSS tema TobaAI ke halaman."""
    st.markdown(f"""
    <style>
      :root {{
        --toba-primary: {PRIMARY};
        --toba-teal: {TEAL};
        --toba-ink: {INK};
        --toba-bg: {BG};
      }}
      /* latar utama & teks */
      .stApp {{ background: linear-gradient(180deg, {BG} 0%, #FFFFFF 55%); }}
      .block-container {{ padding-top: 1.6rem; }}
      h1, h2, h3, h4 {{ color: {INK}; font-weight: 700; letter-spacing: -0.01em; }}
      /* judul dengan aksen teal seperti "Toba[AI]" */
      .toba-title span.ai {{ color: {TEAL}; }}

      /* tombol utama: biru -> teal */
      .stButton > button[kind="primary"], .stButton > button:first-child {{
        background: linear-gradient(90deg, {PRIMARY}, {TEAL});
        color: #fff; border: 0; border-radius: 10px; font-weight: 600;
        box-shadow: 0 4px 14px rgba(30,111,224,0.25);
      }}
      .stButton > button:hover {{ filter: brightness(1.05); }}

      /* sidebar */
      section[data-testid="stSidebar"] {{
        background: {CARD};
        border-right: 1px solid #E5EEFB;
      }}
      section[data-testid="stSidebar"] .stButton > button {{
        background: linear-gradient(90deg, {PRIMARY}, {TEAL}); color:#fff;
      }}

      /* tabs */
      .stTabs [data-baseweb="tab-list"] {{ gap: 6px; }}
      .stTabs [data-baseweb="tab"] {{
        background: #EAF2FF; border-radius: 10px 10px 0 0; padding: 8px 14px;
        color: {INK};
      }}
      .stTabs [aria-selected="true"] {{
        background: linear-gradient(90deg, {PRIMARY}, {TEAL}); color: #fff;
      }}

      /* kartu ringkasan */
      .toba-card {{
        background: {CARD}; border: 1px solid #E5EEFB; border-left: 4px solid {TEAL};
        border-radius: 12px; padding: 12px 16px; margin: 6px 0 14px 0;
        box-shadow: 0 2px 10px rgba(15,34,51,0.05);
      }}
      .toba-dim {{ color: #4A6076; font-size: 0.92rem; }}

      /* chat bubbles */
      .stChatMessage {{ border-radius: 12px; }}

      /* metric & expander aksen */
      div[data-testid="stMetricValue"] {{ color: {PRIMARY}; }}
      .streamlit-expanderHeader {{ color: {INK}; font-weight: 600; }}

      /* dataframe header */
      .stDataFrame thead tr th {{ background: #EAF2FF !important; color: {INK} !important; }}
    </style>
    """, unsafe_allow_html=True)


def header() -> None:
    """Judul bergaya TobaAI (Toba + AI teal)."""
    st.markdown(
        "<h1 class='toba-title' style='margin-bottom:0'>Toba<span class='ai'>AI</span> "
        "<span style='font-weight:600;color:#4A6076;font-size:1.1rem'>Travel Assistant</span></h1>",
        unsafe_allow_html=True)
    st.caption("Danau Toba — rekomendasi, itinerary & AI Companion")
