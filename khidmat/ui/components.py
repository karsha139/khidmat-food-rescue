"""Reusable accessible UI components for Khidmat dashboards."""

from __future__ import annotations

import html
from typing import Any

import pandas as pd
import streamlit as st

from khidmat.config import STATUS_BADGE_COLORS, STATUS_ICONS
from khidmat.i18n import (
    category_label,
    role_label,
    status_label,
    t,
    unit_label,
    urgency_label,
)


def page_header(title: str, subtitle: str, role_badge: str | None = None) -> None:
    """Render a consistent luxury minimal role header with gold accent rule."""
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.html(
            f"""
            <div class="kh-accent-bar">
                <h2>{safe_title}</h2>
                <p>{safe_sub}</p>
            </div>
            """
        )
        if role_badge:
            st.badge(role_badge, icon=":material/verified_user:", color="primary")


def status_badge(status: str, lang: str) -> None:
    """Display a color + icon + text badge (never color alone)."""
    color = STATUS_BADGE_COLORS.get(status, "gray")
    icon = STATUS_ICONS.get(status)
    label = status_label(status, lang)
    st.badge(label, icon=icon, color=color)


def urgency_badge(urgency: str, lang: str) -> None:
    color = STATUS_BADGE_COLORS.get(urgency, "gray")
    icon_map = {
        "High": ":material/priority_high:",
        "Medium": ":material/remove:",
        "Low": ":material/arrow_downward:",
    }
    st.badge(urgency_label(urgency, lang), icon=icon_map.get(urgency), color=color)


def empty_state(message: str) -> None:
    st.html(f'<div class="kh-empty">{html.escape(message)}</div>')


def render_sidebar_brand(lang: str) -> None:
    st.html(
        f"""
        <div class="kh-brand-mark">
            <span class="kh-brand-monogram">K</span>
            <div>
                <div class="kh-brand-title">{html.escape(t("app_name", lang))}</div>
                <div class="kh-brand-sub">{html.escape(t("app_subtitle", lang))}</div>
            </div>
        </div>
        """
    )


def render_sidebar_user_card(user: dict[str, Any], lang: str) -> None:
    name = html.escape(str(user.get("name", "")))
    email = html.escape(str(user.get("email", "")))
    r_label = html.escape(role_label(str(user.get("role", "")), lang))
    area = html.escape(str(user.get("area") or ""))
    area_html = f'<div style="color:#BFD2CA;font-size:0.78rem;margin-top:0.25rem;">{area}</div>' if area else ""
    st.html(
        f"""
        <div style="background:#163830;border:1px solid #214A40;border-radius:10px;padding:0.8rem 0.9rem;margin:0.4rem 0 0.7rem 0;">
            <div style="color:#FFFFFF;font-weight:600;font-size:0.95rem;">{name}</div>
            <div style="color:#C9DAD3;font-size:0.8rem;word-break:break-word;">{email}</div>
            <span class="kh-role-chip">{r_label}</span>
            {area_html}
        </div>
        """
    )


def bar_chart_echarts(df: pd.DataFrame, x_col: str, y_col: str, alt: str, color: str = "#123B32", height: int = 280) -> None:
    """Render a themed Apache ECharts bar chart backed by dataset.source."""
    if df.empty or df[y_col].sum() == 0:
        empty_state(alt)
        return
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "grid": {"left": 14, "right": 14, "top": 20, "bottom": 18, "containLabel": True},
            "dataset": {"source": df[[x_col, y_col]]},
            "xAxis": {"type": "category", "axisLabel": {"interval": 0, "rotate": 0 if len(df) <= 5 else 20}},
            "yAxis": {"type": "value", "minInterval": 1},
            "series": [
                {
                    "type": "bar",
                    "encode": {"x": x_col, "y": y_col},
                    "barMaxWidth": 44,
                    "itemStyle": {"color": color},
                }
            ],
        },
        height=height,
        alt=alt,
    )


def donut_chart_echarts(df: pd.DataFrame, name_col: str, val_col: str, alt: str, height: int = 300) -> None:
    """Render a themed Apache ECharts donut chart backed by dataset.source."""
    if df.empty or df[val_col].sum() == 0:
        empty_state(alt)
        return
    st.echarts_chart(
        {
            "tooltip": {"trigger": "item", "formatter": "{b}: {c} ({d}%)"},
            "legend": {"bottom": 0},
            "dataset": {"source": df[[name_col, val_col]]},
            "series": [
                {
                    "type": "pie",
                    "radius": ["38%", "64%"],
                    "center": ["50%", "39%"],
                    "avoidLabelOverlap": True,
                    "encode": {"itemName": name_col, "value": val_col},
                    "label": {
                        "show": True,
                        "position": "inside",
                        "formatter": "{d}%",
                        "color": "#FFFFFF",
                        "fontWeight": 600,
                        "fontSize": 11,
                        "textBorderColor": "#102A24",
                        "textBorderWidth": 1.5,
                    },
                    "labelLine": {"show": False},
                    "itemStyle": {"borderColor": "#FFFFFF", "borderWidth": 2},
                }
            ],
        },
        height=height,
        alt=alt,
    )


def localize_donations_df(rows: list[dict[str, Any]], lang: str) -> pd.DataFrame:
    """Convert raw donation dicts to a clean, localized dataframe."""
    if not rows:
        return pd.DataFrame()
    records = []
    for r in rows:
        records.append(
            {
                t("id", lang): r["id"],
                t("food_name", lang).replace(" *", ""): r["food_name"],
                t("food_category", lang).replace(" *", ""): category_label(r["food_type"], lang),
                t("quantity", lang).replace(" *", ""): f"{r['quantity']} {unit_label(r.get('unit', 'portions'), lang)}",
                t("area", lang): r["location"],
                t("pickup_by", lang): r["pickup_by"],
                t("status", lang): status_label(r["status"], lang),
                t("donor", lang): r.get("donor_name", ""),
                t("volunteer", lang): r.get("volunteer_name") or "—",
                t("linked_donation", lang): f"Req #{r['matched_request_id']}" if r.get("matched_request_id") else "—",
            }
        )
    return pd.DataFrame(records)


def localize_requests_df(rows: list[dict[str, Any]], lang: str) -> pd.DataFrame:
    """Convert raw request dicts to a clean, localized dataframe."""
    if not rows:
        return pd.DataFrame()
    records = []
    for r in rows:
        records.append(
            {
                t("id", lang): r["id"],
                t("request_type", lang).replace(" *", ""): t(f"type_{r['request_type']}", lang),
                t("details", lang): r["details"],
                t("quantity", lang).replace(" *", ""): r["quantity"],
                t("area", lang): r["location"],
                t("urgency", lang).replace(" *", ""): urgency_label(r["urgency"], lang),
                t("status", lang): status_label(r["status"], lang),
                t("linked_donation", lang): f"#{r['linked_donation_id']}" if r.get("linked_donation_id") else "—",
                t("admin_note", lang): r.get("admin_note") or "—",
            }
        )
    return pd.DataFrame(records)
