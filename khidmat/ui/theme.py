"""Targeted theme CSS for RTL Urdu support, luxury accents, and mobile safety.

Core colors, typography, sidebar palette, chart palette, borders, and spacing are
configured natively in .streamlit/config.toml.
"""

from __future__ import annotations

import streamlit as st

from khidmat.i18n import is_rtl


def apply_runtime_styles(lang: str) -> None:
    """Inject minimal CSS for RTL mode (Urdu) and responsive brand polish."""
    rtl = is_rtl(lang)
    direction_css = (
        """
        @import url('https://fonts.googleapis.com/css2?family=Noto+Sans+Arabic:wght@400;500;600;700&display=swap');
        .stMainBlockContainer,
        .stMainBlockContainer p,
        .stMainBlockContainer h1,
        .stMainBlockContainer h2,
        .stMainBlockContainer h3,
        .stMainBlockContainer label,
        .stMainBlockContainer li,
        .stMainBlockContainer input,
        .stMainBlockContainer textarea {
            direction: rtl;
            text-align: right;
            font-family: 'Noto Sans Arabic', 'Inter', 'Segoe UI', sans-serif !important;
            line-height: 1.7;
        }
        .stMainBlockContainer [data-testid="stMetric"] {
            direction: rtl;
            text-align: right;
        }
        .kh-accent-bar {
            border-right: 4px solid #B89552 !important;
            border-left: none !important;
            padding-right: 1rem !important;
            padding-left: 0 !important;
        }
        .kh-hero {
            direction: rtl;
            text-align: right;
        }
        """
        if rtl
        else ""
    )

    css = f"""
    <style>
        .stApp {{
            overflow-x: hidden;
        }}
        .kh-hero {{
            background: #123B32;
            color: #F5F8F6;
            border: 1px solid #102A24;
            border-top: 3px solid #B89552;
            border-radius: 12px;
            padding: 1.75rem 2rem;
            margin-bottom: 1rem;
        }}
        .kh-hero-badge {{
            display: inline-block;
            color: #E5C98B;
            border: 1px solid rgba(184, 149, 82, 0.55);
            border-radius: 999px;
            padding: 0.2rem 0.7rem;
            font-size: 0.78rem;
            font-weight: 600;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            margin-bottom: 0.7rem;
        }}
        .kh-hero h1 {{
            color: #FFFFFF !important;
            font-size: clamp(1.55rem, 2.8vw, 2.2rem);
            font-weight: 700;
            margin: 0 0 0.5rem 0;
            line-height: 1.25;
        }}
        .kh-hero p {{
            color: #DDE8E3 !important;
            font-size: 0.98rem;
            line-height: 1.6;
            margin: 0;
            max-width: 68ch;
        }}
        .kh-accent-bar {{
            border-left: 4px solid #B89552;
            padding-left: 0.95rem;
            margin-bottom: 0.85rem;
        }}
        .kh-accent-bar h2 {{
            color: #102A24;
            margin: 0;
            font-size: 1.45rem;
            font-weight: 700;
        }}
        .kh-accent-bar p {{
            color: #51665F;
            margin: 0.15rem 0 0 0;
            font-size: 0.92rem;
        }}
        .kh-brand-mark {{
            display: flex;
            align-items: center;
            gap: 0.65rem;
            margin-bottom: 0.5rem;
        }}
        .kh-brand-monogram {{
            width: 34px;
            height: 34px;
            border-radius: 8px;
            background: #B89552;
            color: #102A24;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-weight: 800;
            font-size: 1.05rem;
            flex-shrink: 0;
        }}
        .kh-brand-title {{
            color: #FFFFFF;
            font-weight: 700;
            font-size: 1.15rem;
            line-height: 1.15;
        }}
        .kh-brand-sub {{
            color: #BFD2CA;
            font-size: 0.78rem;
        }}
        .kh-empty {{
            background: #FFFFFF;
            border: 1px dashed #C7D7CE;
            border-radius: 10px;
            padding: 1.5rem 1.25rem;
            text-align: center;
            color: #51665F;
            font-size: 0.95rem;
        }}
        .kh-role-chip {{
            display: inline-block;
            background: #163830;
            color: #E5C98B;
            border: 1px solid rgba(184, 149, 82, 0.45);
            border-radius: 6px;
            padding: 0.18rem 0.55rem;
            font-size: 0.78rem;
            font-weight: 600;
            margin-top: 0.25rem;
        }}
        @media (max-width: 640px) {{
            .kh-hero {{
                padding: 1.25rem 1.15rem;
            }}
            .kh-accent-bar h2 {{
                font-size: 1.25rem;
            }}
        }}
        {direction_css}
    </style>
    """
    st.html(css)
