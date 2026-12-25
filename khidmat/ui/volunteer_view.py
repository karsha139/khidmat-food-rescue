"""Volunteer dashboard — browse/claim pickups atomically and advance deliveries."""

from __future__ import annotations

from typing import Any

import streamlit as st

from khidmat.config import FOOD_CATEGORIES, VOLUNTEER_DELIVERY_TRANSITIONS
from khidmat.i18n import (
    category_label,
    role_label,
    status_label,
    t,
    unit_label,
)
from khidmat.services import (
    ServiceError,
    advance_donation_status,
    claim_donation,
    list_available_donations,
    list_volunteer_donations,
)
from khidmat.ui.components import empty_state, page_header, status_badge


def render_volunteer_view(user: dict[str, Any], lang: str) -> None:
    page_header(t("vol_title", lang), t("vol_subtitle", lang), role_label("Volunteer", lang))

    available = list_available_donations()
    mine = list_volunteer_donations(user)
    active = [r for r in mine if r["status"] in ("CLAIMED", "PICKED_UP", "OUT_FOR_DELIVERY")]
    completed = [r for r in mine if r["status"] == "DELIVERED"]

    with st.grid(3, gap="small"):
        st.metric(t("kpi_open_pickups", lang), len(available), icon=":material/inventory_2:", border=True, height="stretch")
        st.metric(t("kpi_assigned", lang), len(active), icon=":material/local_shipping:", border=True, height="stretch")
        st.metric(t("kpi_vol_completed", lang), len(completed), icon=":material/task_alt:", border=True, height="stretch")

    tab_open, tab_active, tab_done = st.tabs(
        [
            f":material/search: {t('vol_tab_available', lang)}",
            f":material/route: {t('vol_tab_assigned', lang)}",
            f":material/check_circle: {t('vol_tab_completed', lang)}",
        ]
    )

    with tab_open:
        f1, f2 = st.columns([2, 1])
        with f1:
            q_search = st.text_input(
                t("search", lang),
                placeholder=t("pickup_location_ph", lang),
                key="vol_search",
            ).strip().lower()
        with f2:
            cat_filter = st.selectbox(
                t("food_category", lang).replace(" *", ""),
                options=["ALL", *FOOD_CATEGORIES],
                format_func=lambda x: t("all", lang) if x == "ALL" else category_label(x, lang),
                key="vol_cat_filter",
            )

        filtered = [
            r
            for r in available
            if (cat_filter == "ALL" or r["food_type"] == cat_filter)
            and (
                not q_search
                or q_search in r["food_name"].lower()
                or q_search in r["location"].lower()
                or q_search in (r.get("description") or "").lower()
            )
        ]

        if not filtered:
            empty_state(t("no_available_donations", lang))
        else:
            for r in filtered:
                with st.container(border=True):
                    c1, c2 = st.columns([3, 1], vertical_alignment="center")
                    with c1:
                        st.markdown(f"**#{r['id']} · {r['food_name']}**")
                        st.caption(
                            f"{r['quantity']} {unit_label(r.get('unit', 'portions'), lang)} · "
                            f"{category_label(r['food_type'], lang)} · {r['location']}"
                        )
                        st.caption(f"{t('pickup_by', lang)}: {r['pickup_by']} · {t('donor', lang)}: {r['donor_name']}")
                        if r.get("description"):
                            st.write(r["description"])
                        meta_parts = [x for x in [r.get("prep_info"), r.get("safety_notes")] if x]
                        if meta_parts:
                            st.caption(" · ".join(meta_parts))
                    with c2:
                        status_badge(r["status"], lang)
                        if st.button(
                            t("claim_pickup", lang),
                            type="primary",
                            icon=":material/assignment_ind:",
                            key=f"claim_{r['id']}",
                            width="stretch",
                        ):
                            try:
                                claim_donation(user, int(r["id"]))
                                st.success(t("pickup_claimed", lang), icon=":material/check_circle:")
                                st.rerun()
                            except ServiceError as exc:
                                st.warning(t(exc.key, lang), icon=":material/warning:")
                                st.rerun()

    with tab_active:
        if not active:
            empty_state(t("no_assigned_deliveries", lang))
        else:
            for r in active:
                with st.container(border=True):
                    head_l, head_r = st.columns([3, 1], vertical_alignment="center")
                    with head_l:
                        st.markdown(f"**#{r['id']} · {r['food_name']}**")
                        st.caption(
                            f"{r['quantity']} {unit_label(r.get('unit', 'portions'), lang)} · "
                            f"{r['location']} · {t('pickup_by', lang)}: {r['pickup_by']}"
                        )
                    with head_r:
                        status_badge(r["status"], lang)

                    if r.get("contact"):
                        st.caption(f":material/call: {t('contact_private_note', lang)}: {r['contact']}")
                    if r.get("safety_notes"):
                        st.caption(f":material/shield: {r['safety_notes']}")

                    # Linear visual step indicator
                    steps = ["CLAIMED", "PICKED_UP", "OUT_FOR_DELIVERY", "DELIVERED"]
                    idx = steps.index(r["status"]) if r["status"] in steps else 0
                    st.progress((idx + 1) / len(steps), text=status_label(r["status"], lang))

                    next_opts = VOLUNTEER_DELIVERY_TRANSITIONS.get(r["status"], ())
                    if next_opts:
                        next_status = next_opts[0]
                        a1, a2 = st.columns([2, 1], vertical_alignment="bottom")
                        with a1:
                            note = st.text_input(
                                t("delivery_note", lang),
                                placeholder=t("delivery_note_ph", lang),
                                key=f"vol_note_{r['id']}",
                            )
                        with a2:
                            if st.button(
                                f"{t('save_status', lang)}: {status_label(next_status, lang)}",
                                type="primary",
                                icon=":material/arrow_forward:",
                                key=f"vol_adv_{r['id']}",
                                width="stretch",
                            ):
                                try:
                                    advance_donation_status(user, int(r["id"]), next_status, note)
                                    st.success(t("status_updated", lang), icon=":material/check_circle:")
                                    st.rerun()
                                except ServiceError as exc:
                                    st.error(t(exc.key, lang), icon=":material/error:")

    with tab_done:
        if not completed:
            empty_state(t("no_completed_deliveries", lang))
        else:
            import pandas as pd

            done_df = pd.DataFrame(
                [
                    {
                        t("id", lang): r["id"],
                        t("food_name", lang).replace(" *", ""): r["food_name"],
                        t("quantity", lang).replace(" *", ""): f"{r['quantity']} {unit_label(r.get('unit', 'portions'), lang)}",
                        t("area", lang): r["location"],
                        t("status", lang): status_label(r["status"], lang),
                        t("updated_at", lang): r.get("updated_at") or r["created_at"],
                    }
                    for r in completed
                ]
            )
            st.dataframe(done_df, width="stretch", hide_index=True, alt="Completed deliveries by this volunteer")
