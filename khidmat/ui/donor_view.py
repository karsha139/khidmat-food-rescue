"""Donor dashboard — create safe donations, monitor pickups, cancel with audit log."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

import streamlit as st

from khidmat.config import FOOD_CATEGORIES, QUANTITY_UNITS
from khidmat.i18n import (
    category_label,
    role_label,
    status_label,
    t,
    unit_label,
)
from khidmat.services import (
    ServiceError,
    cancel_donation,
    create_donation,
    list_delivery_events_for_donor,
    list_donations_for_donor,
)
from khidmat.ui.components import (
    empty_state,
    localize_donations_df,
    page_header,
    status_badge,
)


def _render_cancel_dialog(actor: dict[str, Any], donation_id: int, food_name: str, lang: str) -> None:
    @st.dialog(t("cancel_donation", lang), icon=":material/warning:")
    def _dialog() -> None:
        st.warning(f"{t('cancel_donation_confirm', lang)} (#{donation_id} · {food_name})")
        reason = st.text_input(t("reason", lang), key=f"donor_cancel_reason_{donation_id}")
        c1, c2 = st.columns(2)
        with c1:
            if st.button(t("confirm", lang), type="primary", width="stretch", key=f"donor_cancel_ok_{donation_id}"):
                try:
                    cancel_donation(actor, donation_id, reason)
                    st.success(t("donation_cancelled", lang))
                    st.rerun()
                except ServiceError as exc:
                    st.error(t(exc.key, lang))
        with c2:
            if st.button(t("cancel", lang), width="stretch", key=f"donor_cancel_abort_{donation_id}"):
                st.rerun()

    _dialog()


def render_donor_view(user: dict[str, Any], lang: str) -> None:
    page_header(t("donor_title", lang), t("donor_subtitle", lang), role_label("Donor", lang))

    rows = list_donations_for_donor(user)
    available_count = sum(1 for r in rows if r["status"] == "AVAILABLE")
    active_count = sum(1 for r in rows if r["status"] in ("CLAIMED", "PICKED_UP", "OUT_FOR_DELIVERY"))
    delivered_count = sum(1 for r in rows if r["status"] == "DELIVERED")
    total_units = sum(int(r["quantity"]) for r in rows if r["status"] != "CANCELLED")

    with st.grid(4, gap="small"):
        st.metric(t("kpi_my_donations", lang), len(rows), icon=":material/inventory_2:", border=True, height="stretch")
        st.metric(t("kpi_available", lang), available_count, icon=":material/check_circle:", border=True, height="stretch")
        st.metric(t("kpi_active_pickups", lang), active_count, icon=":material/local_shipping:", border=True, height="stretch")
        st.metric(t("kpi_delivered", lang), delivered_count, delta=f"{total_units} {t('kpi_total_qty', lang)}", delta_arrow="off", icon=":material/volunteer_activism:", border=True, height="stretch")

    tab_new, tab_records, tab_history = st.tabs(
        [
            f":material/add_circle: {t('donor_tab_new', lang)}",
            f":material/list_alt: {t('donor_tab_records', lang)}",
            f":material/history: {t('donor_tab_history', lang)}",
        ]
    )

    with tab_new:
        with st.container(border=True):
            st.caption(t("required_note", lang))
            default_dl = datetime.now() + timedelta(hours=6)
            with st.form("donor_create_form", clear_on_submit=True):
                c1, c2 = st.columns(2)
                with c1:
                    food_name = st.text_input(t("food_name", lang), placeholder=t("food_name_ph", lang))
                    food_type = st.selectbox(
                        t("food_category", lang),
                        options=list(FOOD_CATEGORIES),
                        format_func=lambda c: category_label(c, lang),
                    )
                    q_col, u_col = st.columns([1.2, 1])
                    with q_col:
                        quantity = st.number_input(t("quantity", lang), min_value=1, max_value=10000, value=10, step=1)
                    with u_col:
                        unit = st.selectbox(
                            t("unit", lang),
                            options=list(QUANTITY_UNITS),
                            format_func=lambda u: unit_label(u, lang),
                        )
                    location = st.text_input(
                        t("pickup_location", lang),
                        value=user.get("area") or "",
                        placeholder=t("pickup_location_ph", lang),
                    )
                with c2:
                    d_col, t_col = st.columns(2)
                    with d_col:
                        dl_date = st.date_input(t("pickup_date", lang), value=default_dl.date(), min_value=datetime.now().date())
                    with t_col:
                        dl_time = st.time_input(t("pickup_time", lang), value=time(default_dl.hour, 0))
                    prep_info = st.text_input(t("prep_expiry", lang), placeholder=t("prep_expiry_ph", lang))
                    safety_notes = st.text_input(t("safety_notes", lang), placeholder=t("safety_notes_ph", lang))
                    contact = st.text_input(
                        t("optional_contact", lang),
                        value=user.get("phone") or "",
                        placeholder=t("optional_contact_ph", lang),
                    )

                description = st.text_area(t("description", lang), placeholder=t("description_ph", lang), height=90)
                safety_ok = st.checkbox(t("safety_declaration", lang))
                submitted = st.form_submit_button(
                    t("publish_donation", lang),
                    type="primary",
                    icon=":material/publish:",
                    width="stretch",
                )

            if submitted:
                deadline_dt = datetime.combine(dl_date, dl_time)
                try:
                    create_donation(
                        actor=user,
                        food_name=food_name,
                        food_type=food_type,
                        quantity=int(quantity),
                        unit=unit,
                        description=description,
                        prep_info=prep_info,
                        safety_notes=safety_notes,
                        location=location,
                        deadline_dt=deadline_dt,
                        contact=contact,
                        safety_confirmed=safety_ok,
                    )
                    st.success(t("donation_published", lang), icon=":material/check_circle:")
                    st.rerun()
                except ServiceError as exc:
                    st.error(t(exc.key, lang), icon=":material/error:")
                except Exception:
                    st.error(t("unexpected_error", lang), icon=":material/error:")

    with tab_records:
        if not rows:
            empty_state(t("no_donations_donor", lang))
        else:
            st.caption(t("expire_notice", lang))
            df = localize_donations_df(rows, lang)
            st.dataframe(df, width="stretch", hide_index=True, alt="List of food donations posted by this donor")

            st.space("small")
            for r in rows:
                with st.container(border=True):
                    top_l, top_r = st.columns([3, 1], vertical_alignment="center")
                    with top_l:
                        st.markdown(f"**#{r['id']} · {r['food_name']}**")
                        st.caption(
                            f"{r['quantity']} {unit_label(r.get('unit', 'portions'), lang)} · "
                            f"{category_label(r['food_type'], lang)} · {r['location']} · "
                            f"{t('pickup_by', lang)}: {r['pickup_by']}"
                        )
                    with top_r:
                        status_badge(r["status"], lang)
                    if r.get("safety_notes") or r.get("prep_info"):
                        st.caption(" · ".join(x for x in [r.get("prep_info"), r.get("safety_notes")] if x))
                    if r.get("cancelled_reason"):
                        st.caption(f"{t('reason', lang)}: {r['cancelled_reason']}")
                    if r["status"] in ("AVAILABLE", "CLAIMED"):
                        if st.button(
                            t("cancel_donation", lang),
                            icon=":material/cancel:",
                            key=f"btn_cancel_don_{r['id']}",
                        ):
                            _render_cancel_dialog(user, int(r["id"]), r["food_name"], lang)

    with tab_history:
        events = list_delivery_events_for_donor(user)
        if not events:
            empty_state(t("empty_records", lang))
        else:
            import pandas as pd

            ev_df = pd.DataFrame(
                [
                    {
                        t("id", lang): e["donation_id"],
                        t("food_name", lang).replace(" *", ""): e["food_name"],
                        t("status", lang): f"{status_label(e['old_status'], lang) if e['old_status'] else '—'} → {status_label(e['new_status'], lang)}",
                        t("role", lang): e.get("actor_role") or "—",
                        t("notes", lang): e.get("note") or "—",
                        t("created_at", lang): e["created_at"],
                    }
                    for e in events
                ]
            )
            st.dataframe(ev_df, width="stretch", hide_index=True, alt="Audit timeline for this donor's donations")
