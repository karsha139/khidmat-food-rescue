"""Khidmat — Streamlit entrypoint."""

from __future__ import annotations

import streamlit as st

from khidmat.db import init_db
from khidmat.i18n import LANGUAGES, t
from khidmat.services import expire_overdue_donations, refresh_session_user
from khidmat.ui.admin_view import render_admin_view
from khidmat.ui.auth_view import render_auth_view
from khidmat.ui.components import render_sidebar_brand, render_sidebar_user_card
from khidmat.ui.donor_view import render_donor_view
from khidmat.ui.family_view import render_family_view
from khidmat.ui.theme import apply_runtime_styles
from khidmat.ui.volunteer_view import render_volunteer_view

st.set_page_config(
    page_title="Khidmat | Food rescue & community welfare",
    page_icon=":material/volunteer_activism:",
    layout="wide",
    initial_sidebar_state="auto",
)

# Initialize database schema safely (idempotent, never resets real data)
init_db()
expire_overdue_donations()

# Initialize session defaults cleanly
if "lang" not in st.session_state:
    st.session_state["lang"] = "English"
if "user" not in st.session_state:
    st.session_state["user"] = None

# Sidebar: brand, language switcher (preserves session), user info, logout
with st.sidebar:
    render_sidebar_brand(st.session_state["lang"])
    st.segmented_control(
        "Language / زبان",
        options=list(LANGUAGES),
        default=st.session_state["lang"],
        required=True,
        key="lang_selector",
        width="stretch",
        on_change=lambda: st.session_state.__setitem__("lang", st.session_state.get("lang_selector") or "English"),
    )
    lang = st.session_state.get("lang") or "English"
    apply_runtime_styles(lang)

    # Re-validate active user against DB (handles suspension/revocation safely)
    current_user = st.session_state.get("user")
    if current_user:
        fresh_user = refresh_session_user(int(current_user["id"]))
        if fresh_user is None:
            st.session_state["user"] = None
            st.warning(t("session_expired", lang))
        else:
            st.session_state["user"] = fresh_user
            current_user = fresh_user

    if current_user:
        render_sidebar_user_card(current_user, lang)
        if st.button(
            t("logout", lang),
            icon=":material/logout:",
            width="stretch",
            key="sidebar_logout_btn",
        ):
            st.session_state["user"] = None
            st.session_state.pop("last_ai_result", None)
            st.rerun()
        st.space("small")
    st.caption(t("platform_pillars", lang))
    st.caption(t("demo_banner", lang))

# Main routing
user = st.session_state.get("user")
if not user:
    render_auth_view(lang)
elif user["role"] == "Donor":
    render_donor_view(user, lang)
elif user["role"] == "Volunteer":
    render_volunteer_view(user, lang)
elif user["role"] == "Family":
    render_family_view(user, lang)
elif user["role"] == "Admin":
    render_admin_view(user, lang)

st.space("medium")
st.caption(t("footer_note", lang))
