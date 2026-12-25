"""Family assistance dashboard — private Food and Medical request workflows."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from khidmat.config import REQUEST_TYPES, URGENCY_LEVELS
from khidmat.i18n import (
    request_type_label,
    role_label,
    status_label,
    t,
    urgency_label,
)
from khidmat.services import (
    ServiceError,
    create_family_request,
    list_activity_for_family,
    list_requests_for_family,
)
from khidmat.ui.components import (
    empty_state,
    localize_requests_df,
    page_header,
    status_badge,
    urgency_badge,
)


def render_family_view(user: dict[str, Any], lang: str) -> None:
    page_header(t("family_title", lang), t("family_subtitle", lang), role_label("Family", lang))

    rows = list_requests_for_family(user)
    pending_count = sum(1 for r in rows if r["status"] in ("PENDING", "UNDER_REVIEW"))
    approved_count = sum(1 for r in rows if r["status"] == "APPROVED")
    fulfilled_count = sum(1 for r in rows if r["status"] == "FULFILLED")

    with st.grid(4, gap="small"):
        st.metric(t("kpi_my_requests", lang), len(rows), icon=":material/support:", border=True, height="stretch")
        st.metric(t("kpi_pending", lang), pending_count, icon=":material/hourglass_top:", border=True, height="stretch")
        st.metric(t("kpi_approved", lang), approved_count, icon=":material/verified:", border=True, height="stretch")
        st.metric(t("kpi_fulfilled", lang), fulfilled_count, icon=":material/task_alt:", border=True, height="stretch")

    tab_new, tab_mine, tab_hist = st.tabs(
        [
            f":material/edit_note: {t('fam_tab_new', lang)}",
            f":material/lock: {t('fam_tab_mine', lang)}",
            f":material/history: {t('fam_tab_history', lang)}",
        ]
    )

    with tab_new:
        with st.container(border=True):
            req_type = st.segmented_control(
                t("request_type", lang),
                options=list(REQUEST_TYPES),
                default="Food",
                format_func=lambda rt: request_type_label(rt, lang),
                key="fam_req_type",
            ) or "Food"

            if req_type == "Medical":
                st.info(t("medical_notice", lang), icon=":material/medical_services:")

            with st.form("family_request_form", clear_on_submit=True):
                c1, c2 = st.columns(2)
                with c1:
                    location = st.text_input(
                        t("req_location", lang),
                        value=user.get("area") or "",
                        placeholder=t("req_location_ph", lang),
                    )
                    urgency = st.selectbox(
                        t("urgency", lang),
                        options=list(URGENCY_LEVELS),
                        format_func=lambda u: urgency_label(u, lang),
                    )
                with c2:
                    qty = st.number_input(t("req_qty", lang), min_value=1, max_value=5000, value=5, step=1)
                    notes = st.text_input(t("req_notes", lang), placeholder=t("req_notes_ph", lang))

                details = st.text_area(t("req_details", lang), placeholder=t("req_details_ph", lang), height=100)
                submitted = st.form_submit_button(
                    t("submit_request", lang),
                    type="primary",
                    icon=":material/lock:",
                    width="stretch",
                )

            if submitted:
                try:
                    create_family_request(
                        actor=user,
                        request_type=req_type,
                        details=details,
                        quantity=int(qty),
                        location=location,
                        urgency=urgency,
                        notes=notes,
                    )
                    st.success(t("request_submitted", lang), icon=":material/check_circle:")
                    st.rerun()
                except ServiceError as exc:
                    st.error(t(exc.key, lang), icon=":material/error:")
                except Exception:
                    st.error(t("unexpected_error", lang), icon=":material/error:")

    with tab_mine:
        if not rows:
            empty_state(t("no_requests_family", lang))
        else:
            st.dataframe(
                localize_requests_df(rows, lang),
                width="stretch",
                hide_index=True,
                alt="Private list of assistance requests submitted by this family",
            )
            st.space("small")
            for r in rows:
                with st.container(border=True):
                    top_l, top_r = st.columns([3, 1.4], vertical_alignment="center")
                    with top_l:
                        st.markdown(f"**#{r['id']} · {request_type_label(r['request_type'], lang)}**")
                        st.write(r["details"])
                        st.caption(f"{t('area', lang)}: {r['location']} · {t('quantity', lang).replace(' *', '')}: {r['quantity']}")
                    with top_r:
                        with st.container(horizontal=True, horizontal_alignment="right"):
                            urgency_badge(r["urgency"], lang)
                            status_badge(r["status"], lang)
                    if r["request_type"] == "Medical":
                        st.caption(f":material/medical_services: {t('medical_workflow_badge', lang)}")
                    if r.get("admin_note"):
                        st.caption(f"**{t('admin_note', lang)}:** {r['admin_note']}")

    with tab_hist:
        logs = list_activity_for_family(user)
        if not logs:
            empty_state(t("empty_records", lang))
        else:
            hist_df = pd.DataFrame(
                [
                    {
                        t("id", lang): l["request_id"],
                        t("status", lang): f"{status_label(l['old_status'], lang) if l['old_status'] else '—'} → {status_label(l['new_status'], lang)}",
                        t("role", lang): l.get("actor_role") or "—",
                        t("notes", lang): l.get("reason") or "—",
                        t("created_at", lang): l["created_at"],
                    }
                    for l in logs
                ]
            )
            st.dataframe(hist_df, width="stretch", hide_index=True, alt="Update history for this family's requests")
