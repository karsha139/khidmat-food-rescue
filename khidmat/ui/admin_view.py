"""Admin control center — Overview, Donations, Requests, Users, AI Matching, Audit."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pandas as pd
import streamlit as st

from khidmat.config import (
    ADMIN_REQUEST_TRANSITIONS,
    DONATION_STATUSES,
    REQUEST_STATUSES,
    REQUEST_TYPES,
    ROLES,
    URGENCY_LEVELS,
)
from khidmat.i18n import (
    category_label,
    request_type_label,
    role_label,
    status_label,
    t,
    unit_label,
    urgency_label,
)
from khidmat.matching import (
    generate_matches_for_donation,
    is_gemini_configured,
    list_matches_admin,
    review_match,
)
from khidmat.services import (
    ServiceError,
    cancel_donation,
    get_admin_stats,
    list_activity_logs_admin,
    list_all_donations_admin,
    list_all_requests_admin,
    list_all_users_admin,
    list_delivery_events_admin,
    seed_demo_data,
    set_user_active_status,
    update_request_status,
)
from khidmat.ui.components import (
    bar_chart_echarts,
    donut_chart_echarts,
    empty_state,
    localize_donations_df,
    page_header,
    status_badge,
    urgency_badge,
)


def _render_overview_tab(user: dict[str, Any], stats: dict[str, int], donations: list[dict[str, Any]], requests: list[dict[str, Any]], users: list[dict[str, Any]], lang: str) -> None:
    if stats["total_donations"] == 0 and stats["total_requests"] == 0:
        with st.container(border=True):
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            with c1:
                st.caption(t("demo_data_hint", lang))
            with c2:
                if st.button(t("load_demo_data", lang), type="primary", icon=":material/database:", width="stretch", key="admin_seed_btn"):
                    seed_demo_data()
                    st.success(t("demo_data_loaded", lang), icon=":material/check_circle:")
                    st.rerun()

    st.subheader(t("admin_tab_users", lang))
    with st.grid(4, gap="small"):
        st.metric(t("kpi_total_users", lang), stats["total_users"], icon=":material/group:", border=True, height="stretch")
        st.metric(t("kpi_donors", lang), stats["donors"], icon=":material/restaurant:", border=True, height="stretch")
        st.metric(t("kpi_volunteers", lang), stats["volunteers"], icon=":material/local_shipping:", border=True, height="stretch")
        st.metric(t("kpi_families", lang), stats["families"], icon=":material/home:", border=True, height="stretch")

    st.subheader(t("admin_tab_donations", lang))
    with st.grid(4, gap="small"):
        st.metric(t("kpi_total_donations", lang), stats["total_donations"], icon=":material/inventory_2:", border=True, height="stretch")
        st.metric(t("kpi_available", lang), stats["available_donations"], icon=":material/check_circle:", border=True, height="stretch")
        st.metric(t("kpi_claimed", lang), stats["claimed_donations"], icon=":material/route:", border=True, height="stretch")
        st.metric(t("kpi_delivered", lang), stats["delivered_donations"], delta=f"{stats['expired_donations']} {t('kpi_expired', lang)}", delta_arrow="off", icon=":material/task_alt:", border=True, height="stretch")

    st.subheader(t("admin_tab_requests", lang))
    with st.grid(4, gap="small"):
        st.metric(t("kpi_total_requests", lang), stats["total_requests"], icon=":material/support:", border=True, height="stretch")
        st.metric(t("kpi_pending_review", lang), stats["pending_requests"], icon=":material/hourglass_top:", border=True, height="stretch")
        st.metric(t("kpi_approved_req", lang), stats["approved_requests"], icon=":material/verified:", border=True, height="stretch")
        st.metric(t("kpi_fulfilled_req", lang), stats["fulfilled_requests"], icon=":material/done_all:", border=True, height="stretch")

    st.space("small")

    ch1, ch2 = st.columns(2)
    with ch1:
        with st.card(t("chart_donation_status", lang), icon=":material/bar_chart:"):
            counts = Counter(d["status"] for d in donations)
            df_ds = pd.DataFrame(
                [{"label": status_label(s, lang), "count": counts.get(s, 0)} for s in DONATION_STATUSES if counts.get(s, 0) > 0]
            )
            bar_chart_echarts(df_ds, "label", "count", t("no_data_chart", lang), color="#123B32")
    with ch2:
        with st.card(t("chart_donation_category", lang), icon=":material/pie_chart:"):
            counts = Counter(d["food_type"] for d in donations)
            df_cat = pd.DataFrame(
                [{"label": category_label(k, lang), "count": v} for k, v in counts.items()]
            )
            donut_chart_echarts(df_cat, "label", "count", t("no_data_chart", lang))

    ch3, ch4 = st.columns(2)
    with ch3:
        with st.card(t("chart_request_status", lang), icon=":material/bar_chart:"):
            counts = Counter(r["status"] for r in requests)
            df_rs = pd.DataFrame(
                [{"label": status_label(s, lang), "count": counts.get(s, 0)} for s in REQUEST_STATUSES if counts.get(s, 0) > 0]
            )
            bar_chart_echarts(df_rs, "label", "count", t("no_data_chart", lang), color="#16845B")
    with ch4:
        with st.card(t("chart_user_roles", lang), icon=":material/pie_chart:"):
            counts = Counter(u["role"] for u in users)
            df_ur = pd.DataFrame(
                [{"label": role_label(r, lang), "count": counts.get(r, 0)} for r in ROLES if counts.get(r, 0) > 0]
            )
            donut_chart_echarts(df_ur, "label", "count", t("no_data_chart", lang))


def _render_donations_tab(user: dict[str, Any], donations: list[dict[str, Any]], lang: str) -> None:
    f1, f2 = st.columns([2, 1])
    with f1:
        search = st.text_input(t("search", lang), key="adm_don_search", placeholder=t("food_name_ph", lang)).strip().lower()
    with f2:
        st_filter = st.selectbox(
            t("filter_status", lang),
            options=["ALL", *DONATION_STATUSES],
            format_func=lambda x: t("all", lang) if x == "ALL" else status_label(x, lang),
            key="adm_don_status",
        )

    filtered = [
        d
        for d in donations
        if (st_filter == "ALL" or d["status"] == st_filter)
        and (
            not search
            or search in d["food_name"].lower()
            or search in d["location"].lower()
            or search in (d.get("donor_name") or "").lower()
        )
    ]

    if not filtered:
        empty_state(t("empty_records", lang))
        return

    st.dataframe(localize_donations_df(filtered, lang), width="stretch", hide_index=True, alt="Admin table of all donations")

    cancellable = [d for d in filtered if d["status"] not in ("DELIVERED", "EXPIRED", "CANCELLED")]
    if cancellable:
        with st.expander(t("admin_cancel_donation", lang), icon=":material/cancel:"):
            options = {d["id"]: f"#{d['id']} · {d['food_name']} ({status_label(d['status'], lang)})" for d in cancellable}
            sel_id = st.selectbox(t("select_donation", lang), options=list(options.keys()), format_func=lambda i: options[i], key="adm_cancel_id")
            reason = st.text_input(t("reason", lang), key="adm_cancel_reason")
            if st.button(t("admin_cancel_donation", lang), type="primary", key="adm_cancel_btn"):
                try:
                    cancel_donation(user, int(sel_id), reason)
                    st.success(t("donation_cancelled", lang))
                    st.rerun()
                except ServiceError as exc:
                    st.error(t(exc.key, lang))


def _render_requests_tab(user: dict[str, Any], requests: list[dict[str, Any]], donations: list[dict[str, Any]], lang: str) -> None:
    f1, f2, f3, f4 = st.columns(4)
    with f1:
        search = st.text_input(t("search", lang), key="adm_req_search").strip().lower()
    with f2:
        t_filter = st.selectbox(
            t("filter_type", lang),
            options=["ALL", *REQUEST_TYPES],
            format_func=lambda x: t("all", lang) if x == "ALL" else request_type_label(x, lang),
            key="adm_req_type",
        )
    with f3:
        s_filter = st.selectbox(
            t("filter_status", lang),
            options=["ALL", *REQUEST_STATUSES],
            format_func=lambda x: t("all", lang) if x == "ALL" else status_label(x, lang),
            key="adm_req_status",
        )
    with f4:
        u_filter = st.selectbox(
            t("filter_urgency", lang),
            options=["ALL", *URGENCY_LEVELS],
            format_func=lambda x: t("all", lang) if x == "ALL" else urgency_label(x, lang),
            key="adm_req_urg",
        )

    filtered = [
        r
        for r in requests
        if (t_filter == "ALL" or r["request_type"] == t_filter)
        and (s_filter == "ALL" or r["status"] == s_filter)
        and (u_filter == "ALL" or r["urgency"] == u_filter)
        and (
            not search
            or search in r["details"].lower()
            or search in r["location"].lower()
            or search in (r.get("family_name") or "").lower()
        )
    ]

    if not filtered:
        empty_state(t("empty_records", lang))
        return

    df = pd.DataFrame(
        [
            {
                t("id", lang): r["id"],
                t("role_Family", lang): r.get("family_name", ""),
                t("request_type", lang).replace(" *", ""): request_type_label(r["request_type"], lang),
                t("details", lang): r["details"],
                t("quantity", lang).replace(" *", ""): r["quantity"],
                t("area", lang): r["location"],
                t("urgency", lang).replace(" *", ""): urgency_label(r["urgency"], lang),
                t("status", lang): status_label(r["status"], lang),
                t("linked_donation", lang): f"#{r['linked_donation_id']}" if r.get("linked_donation_id") else "—",
            }
            for r in filtered
        ]
    )
    st.dataframe(df, width="stretch", hide_index=True, alt="Admin table of all family requests")

    reviewable = [r for r in filtered if ADMIN_REQUEST_TRANSITIONS.get(r["status"])]
    if reviewable:
        with st.container(border=True):
            st.subheader(t("review_request", lang))
            req_map = {r["id"]: r for r in reviewable}
            sel_id = st.selectbox(
                t("select_request", lang),
                options=list(req_map.keys()),
                format_func=lambda i: f"#{i} · {request_type_label(req_map[i]['request_type'], lang)} · {req_map[i]['location']} ({status_label(req_map[i]['status'], lang)})",
                key="adm_rev_req_id",
            )
            sel_req = req_map[sel_id]
            c1, c2 = st.columns([3, 1.5], vertical_alignment="center")
            with c1:
                st.write(sel_req["details"])
                if sel_req.get("notes"):
                    st.caption(f"{t('notes', lang)}: {sel_req['notes']}")
            with c2:
                urgency_badge(sel_req["urgency"], lang)
                status_badge(sel_req["status"], lang)

            if sel_req["request_type"] == "Medical":
                st.info(t("medical_workflow_badge", lang), icon=":material/medical_services:")

            allowed_next = ADMIN_REQUEST_TRANSITIONS.get(sel_req["status"], ())
            next_status = st.selectbox(
                t("new_status", lang),
                options=list(allowed_next),
                format_func=lambda s: status_label(s, lang),
                key=f"adm_next_req_status_{sel_id}",
            )

            link_don_id = None
            if sel_req["request_type"] == "Food" and next_status in ("APPROVED", "FULFILLED"):
                eligible_dons = [d for d in donations if d["status"] not in ("EXPIRED", "CANCELLED")]
                if eligible_dons:
                    don_opts = [None, *[d["id"] for d in eligible_dons]]
                    don_labels = {d["id"]: f"#{d['id']} · {d['food_name']} ({d['quantity']} {unit_label(d.get('unit','portions'), lang)})" for d in eligible_dons}
                    link_don_id = st.selectbox(
                        t("linked_donation", lang),
                        options=don_opts,
                        format_func=lambda i: t("none", lang) if i is None else don_labels[i],
                        key=f"adm_link_don_{sel_id}",
                    )

            note = st.text_input(t("admin_note", lang), key=f"adm_req_note_{sel_id}")
            verified_ok = True
            if next_status == "FULFILLED":
                verified_ok = st.checkbox(t("verify_fulfill_confirm", lang), key=f"adm_verify_fulfill_{sel_id}")

            if st.button(t("apply_status", lang), type="primary", icon=":material/check:", key=f"adm_apply_req_{sel_id}"):
                try:
                    update_request_status(
                        actor=user,
                        request_id=int(sel_id),
                        new_status=next_status,
                        note=note,
                        linked_donation_id=link_don_id,
                        verified_fulfillment=verified_ok,
                    )
                    st.success(t("request_updated", lang), icon=":material/check_circle:")
                    st.rerun()
                except ServiceError as exc:
                    st.error(t(exc.key, lang), icon=":material/error:")


def _render_users_tab(user: dict[str, Any], users: list[dict[str, Any]], lang: str) -> None:
    f1, f2 = st.columns([2, 1])
    with f1:
        search = st.text_input(t("search", lang), key="adm_usr_search").strip().lower()
    with f2:
        r_filter = st.selectbox(
            t("filter_role", lang),
            options=["ALL", *ROLES],
            format_func=lambda x: t("all", lang) if x == "ALL" else role_label(x, lang),
            key="adm_usr_role",
        )

    filtered = [
        u
        for u in users
        if (r_filter == "ALL" or u["role"] == r_filter)
        and (not search or search in u["name"].lower() or search in u["email"].lower())
    ]

    if not filtered:
        empty_state(t("empty_records", lang))
        return

    df = pd.DataFrame(
        [
            {
                t("id", lang): u["id"],
                t("full_name", lang): u["name"],
                t("email", lang): u["email"],
                t("role", lang): role_label(u["role"], lang),
                t("area", lang): u.get("area") or "—",
                t("status", lang): t("user_status_active", lang) if u.get("is_active") else t("user_status_suspended", lang),
                t("created_at", lang): u["created_at"],
            }
            for u in filtered
        ]
    )
    st.dataframe(df, width="stretch", hide_index=True, alt="Registered users without credential hashes")

    u_map = {u["id"]: u for u in filtered}
    sel_uid = st.selectbox(
        t("select_user", lang),
        options=list(u_map.keys()),
        format_func=lambda i: f"#{i} · {u_map[i]['name']} ({role_label(u_map[i]['role'], lang)})",
        key="adm_sel_uid",
    )
    target = u_map[sel_uid]
    with st.container(border=True):
        c1, c2 = st.columns([2, 1])
        with c1:
            st.markdown(f"**{target['name']}** — {role_label(target['role'], lang)}")
            st.caption(f"{target['email']} · {target.get('area') or '—'}")
        with c2:
            if target.get("is_active"):
                reason = st.text_input(t("reason", lang), key=f"sus_reason_{sel_uid}")
                if st.button(t("suspend_user", lang), icon=":material/block:", key=f"sus_btn_{sel_uid}", width="stretch"):
                    try:
                        set_user_active_status(user, int(sel_uid), False, reason)
                        st.success(t("user_updated", lang))
                        st.rerun()
                    except ServiceError as exc:
                        st.error(t(exc.key, lang))
            else:
                if st.button(t("reactivate_user", lang), type="primary", icon=":material/check_circle:", key=f"re_btn_{sel_uid}", width="stretch"):
                    try:
                        set_user_active_status(user, int(sel_uid), True, "Admin reactivated account")
                        st.success(t("user_updated", lang))
                        st.rerun()
                    except ServiceError as exc:
                        st.error(t(exc.key, lang))

        u_logs = list_activity_logs_admin(user, limit=20, target_user_id=int(sel_uid))
        if u_logs:
            st.caption(t("user_activity", lang))
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            t("actions", lang): l["action"],
                            t("status", lang): f"{l['old_status']} → {l['new_status']}",
                            t("reason", lang): l.get("reason") or "—",
                            t("created_at", lang): l["created_at"],
                        }
                        for l in u_logs
                    ]
                ),
                width="stretch",
                hide_index=True,
                alt="Recent audit activity for the selected user",
            )


def _render_ai_tab(user: dict[str, Any], donations: list[dict[str, Any]], lang: str) -> None:
    st.subheader(t("ai_title", lang))
    st.caption(t("ai_caption", lang))

    if is_gemini_configured():
        st.badge(t("ai_engine_status_gemini", lang), icon=":material/auto_awesome:", color="green")
    else:
        st.badge(t("ai_engine_status_python", lang), icon=":material/memory:", color="blue")

    st.caption(f":material/shield: {t('ai_privacy_note', lang)}")

    available_dons = [d for d in donations if d["status"] == "AVAILABLE"]
    if not available_dons:
        empty_state(t("ai_no_donations", lang))
    else:
        d_map = {d["id"]: d for d in available_dons}
        c1, c2 = st.columns([2.5, 1], vertical_alignment="bottom")
        with c1:
            sel_did = st.selectbox(
                t("select_donation", lang),
                options=list(d_map.keys()),
                format_func=lambda i: f"#{i} · {d_map[i]['food_name']} · {d_map[i]['quantity']} {unit_label(d_map[i].get('unit','portions'), lang)} · {d_map[i]['location']}",
                key="ai_don_id",
            )
        with c2:
            run_clicked = st.button(t("run_ai_match", lang), type="primary", icon=":material/auto_awesome:", width="stretch", key="ai_run_btn")

        if run_clicked:
            result = generate_matches_for_donation(user, int(sel_did), use_gemini=True)
            st.session_state["last_ai_result"] = result

        result = st.session_state.get("last_ai_result")
        if result and result.get("donation") and result["donation"]["id"] == sel_did:
            top = result.get("top_match")
            if not top:
                st.warning(t("ai_no_candidates", lang), icon=":material/info:")
            else:
                with st.container(border=True):
                    st.markdown(f"**{t('ai_score', lang)}: {top['score']}/100** · `{result['engine']}`")
                    st.write(f"**Request #{top['request_id']}** ({top['location']} · {urgency_label(top['urgency'], lang)})")
                    st.write(f"**{t('ai_explanation', lang)}:** {top['reason']}")
                    st.caption(t("ai_advisory_note", lang))
                    if top.get("match_id"):
                        a1, a2 = st.columns(2)
                        with a1:
                            if st.button(t("ai_accept", lang), type="primary", icon=":material/thumb_up:", key=f"ai_acc_{top['match_id']}", width="stretch"):
                                try:
                                    review_match(user, int(top["match_id"]), "ACCEPTED", "Admin accepted recommendation")
                                    st.success(t("ai_match_accepted", lang))
                                    st.rerun()
                                except ServiceError as exc:
                                    st.error(t(exc.key, lang))
                        with a2:
                            if st.button(t("ai_reject", lang), icon=":material/thumb_down:", key=f"ai_rej_{top['match_id']}", width="stretch"):
                                try:
                                    review_match(user, int(top["match_id"]), "REJECTED", "Admin rejected recommendation")
                                    st.info(t("ai_match_rejected", lang))
                                    st.rerun()
                                except ServiceError as exc:
                                    st.error(t(exc.key, lang))

                if len(result.get("candidates", [])) > 1:
                    cand_df = pd.DataFrame(
                        [
                            {
                                t("id", lang): c["request_id"],
                                t("area", lang): c["location"],
                                t("urgency", lang).replace(" *", ""): urgency_label(c["urgency"], lang),
                                t("ai_score", lang): c["score"],
                                t("quantity", lang).replace(" *", ""): f"{c['recommended_quantity']} / {c['requested_quantity']}",
                                t("ai_explanation", lang): c["reason"],
                            }
                            for c in result["candidates"]
                        ]
                    )
                    st.dataframe(cand_df, width="stretch", hide_index=True, alt="Ranked eligible food request candidates")

    st.space("small")
    st.subheader(t("ai_previous_matches", lang))
    history = list_matches_admin(user)
    if not history:
        empty_state(t("empty_records", lang))
    else:
        hdf = pd.DataFrame(
            [
                {
                    t("id", lang): m["id"],
                    t("admin_tab_donations", lang): f"#{m['donation_id']} · {m['food_name']}",
                    t("admin_tab_requests", lang): f"#{m['request_id']} ({m['request_location']})",
                    t("ai_score", lang): m["score"],
                    t("ai_engine", lang): m["engine"],
                    t("status", lang): status_label(m["review_status"], lang),
                    t("ai_explanation", lang): m["explanation"],
                    t("created_at", lang): m["created_at"],
                }
                for m in history
            ]
        )
        st.dataframe(hdf, width="stretch", hide_index=True, alt="History of AI matching recommendations and admin reviews")


def _render_audit_tab(user: dict[str, Any], lang: str) -> None:
    st.subheader(t("delivery_timeline", lang))
    devents = list_delivery_events_admin(user, limit=150)
    if not devents:
        empty_state(t("empty_records", lang))
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        t("id", lang): e["donation_id"],
                        t("food_name", lang).replace(" *", ""): e["food_name"],
                        t("status", lang): f"{status_label(e['old_status'], lang) if e['old_status'] else '—'} → {status_label(e['new_status'], lang)}",
                        t("full_name", lang): e.get("actor_name") or "System",
                        t("role", lang): e.get("actor_role") or "—",
                        t("notes", lang): e.get("note") or "—",
                        t("created_at", lang): e["created_at"],
                    }
                    for e in devents
                ]
            ),
            width="stretch",
            hide_index=True,
            alt="Complete donation delivery transition log",
        )

    st.space("small")
    st.subheader(t("activity_feed", lang))
    alogs = list_activity_logs_admin(user, limit=150)
    if not alogs:
        empty_state(t("empty_records", lang))
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        t("id", lang): a["id"],
                        t("details", lang): f"{a['entity_type']} #{a['entity_id'] or ''}",
                        t("actions", lang): a["action"],
                        t("status", lang): f"{a['old_status']} → {a['new_status']}".strip(" →"),
                        t("full_name", lang): a.get("actor_name") or "System",
                        t("role", lang): a.get("actor_role") or "—",
                        t("reason", lang): a.get("reason") or "—",
                        t("created_at", lang): a["created_at"],
                    }
                    for a in alogs
                ]
            ),
            width="stretch",
            hide_index=True,
            alt="Complete platform audit activity log",
        )


def render_admin_view(user: dict[str, Any], lang: str) -> None:
    page_header(t("admin_title", lang), t("admin_subtitle", lang), role_label("Admin", lang))

    stats = get_admin_stats(user)
    donations = list_all_donations_admin(user)
    requests = list_all_requests_admin(user)
    users = list_all_users_admin(user)

    tabs = st.tabs(
        [
            f":material/dashboard: {t('admin_tab_overview', lang)}",
            f":material/inventory_2: {t('admin_tab_donations', lang)}",
            f":material/support: {t('admin_tab_requests', lang)}",
            f":material/group: {t('admin_tab_users', lang)}",
            f":material/auto_awesome: {t('admin_tab_ai', lang)}",
            f":material/history: {t('admin_tab_audit', lang)}",
        ]
    )

    with tabs[0]:
        _render_overview_tab(user, stats, donations, requests, users, lang)
    with tabs[1]:
        _render_donations_tab(user, donations, lang)
    with tabs[2]:
        _render_requests_tab(user, requests, donations, lang)
    with tabs[3]:
        _render_users_tab(user, users, lang)
    with tabs[4]:
        _render_ai_tab(user, donations, lang)
    with tabs[5]:
        _render_audit_tab(user, lang)
