"""Luxury minimal login and registration landing page."""

from __future__ import annotations

import html

import streamlit as st

from khidmat.config import DEFAULT_ADMIN_EMAIL, PUBLIC_ROLES
from khidmat.i18n import role_label, t
from khidmat.services import ServiceError, login_user, register_user


def render_auth_view(lang: str) -> None:
    """Display Khidmat mission hero, feature pillars, and sign-in / registration forms."""
    st.html(
        f"""
        <section class="kh-hero">
            <div class="kh-hero-badge">{html.escape(t("hero_badge", lang))}</div>
            <h1>{html.escape(t("hero_heading", lang))}</h1>
            <p>{html.escape(t("hero_body", lang))}</p>
        </section>
        """
    )

    p_cols = st.columns(3)
    pillars = [
        (":material/eco:", t("pillar_1_title", lang), t("pillar_1_desc", lang)),
        (":material/local_shipping:", t("pillar_2_title", lang), t("pillar_2_desc", lang)),
        (":material/auto_awesome:", t("pillar_3_title", lang), t("pillar_3_desc", lang)),
    ]
    for col, (icon, heading, desc) in zip(p_cols, pillars):
        with col.card(heading, icon=icon):
            st.caption(desc)

    st.space("small")

    left_col, right_col = st.columns([1.35, 1], gap="large")

    with left_col:
        tab_login, tab_register = st.tabs(
            [f":material/login: {t('login', lang)}", f":material/person_add: {t('register', lang)}"]
        )

        with tab_login:
            with st.container(border=True):
                st.subheader(t("login_heading", lang))
                st.caption(t("login_caption", lang))
                with st.form("login_form"):
                    email = st.text_input(
                        t("email", lang),
                        placeholder="you@example.com",
                        key="login_email",
                    )
                    password = st.text_input(
                        t("password", lang),
                        type="password",
                        key="login_password",
                    )
                    submitted = st.form_submit_button(
                        t("login_button", lang),
                        type="primary",
                        icon=":material/login:",
                        width="stretch",
                    )
                if submitted:
                    try:
                        user = login_user(email, password)
                        st.session_state["user"] = user
                        st.rerun()
                    except ServiceError as exc:
                        st.error(t(exc.key, lang), icon=":material/error:")
                    except Exception:
                        st.error(t("unexpected_error", lang), icon=":material/error:")

        with tab_register:
            with st.container(border=True):
                st.subheader(t("register_heading", lang))
                st.caption(t("register_caption", lang))

                # Outside form so role description updates immediately
                selected_role = st.segmented_control(
                    t("role", lang),
                    options=list(PUBLIC_ROLES),
                    default="Donor",
                    format_func=lambda r: role_label(r, lang),
                    key="reg_role_select",
                    width="stretch",
                ) or "Donor"
                st.caption(t(f"role_desc_{selected_role}", lang))

                with st.form("register_form", clear_on_submit=False):
                    r_col1, r_col2 = st.columns(2)
                    with r_col1:
                        name = st.text_input(t("full_name", lang), key="reg_name")
                        password = st.text_input(t("password", lang), type="password", key="reg_password")
                        phone = st.text_input(t("phone", lang), key="reg_phone", placeholder="03XX-XXXXXXX")
                    with r_col2:
                        email = st.text_input(t("email", lang), key="reg_email", placeholder="you@example.com")
                        confirm_pw = st.text_input(t("confirm_password", lang), type="password", key="reg_confirm_password")
                        area = st.text_input(t("home_area", lang), key="reg_area", placeholder="Saddar, Karachi")

                    accepted = st.checkbox(t("terms_agree", lang), key="reg_terms")
                    reg_submit = st.form_submit_button(
                        t("register_button", lang),
                        type="primary",
                        icon=":material/person_add:",
                        width="stretch",
                    )

                if reg_submit:
                    try:
                        register_user(
                            name=name,
                            email=email,
                            password=password,
                            confirm_password=confirm_pw,
                            role=selected_role,
                            accepted_terms=accepted,
                            phone=phone,
                            area=area,
                        )
                        st.success(t("register_success", lang), icon=":material/check_circle:")
                    except ServiceError as exc:
                        st.error(t(exc.key, lang), icon=":material/error:")
                    except Exception:
                        st.error(t("unexpected_error", lang), icon=":material/error:")

    with right_col:
        with st.card(t("role", lang), icon=":material/groups:", height="content"):
            for role in ("Donor", "Volunteer", "Family", "Admin"):
                st.markdown(f"**{role_label(role, lang)}**")
                st.caption(t(f"role_desc_{role}", lang))

        st.space("small")

        with st.card(t("demo_admin_hint", lang), icon=":material/key:", height="content"):
            st.markdown(f"**{t('email', lang)}:** `{DEFAULT_ADMIN_EMAIL}`")
            st.markdown(f"**{t('password', lang)}:** `Admin@123`")
            st.caption(t("demo_admin_note", lang))
            st.caption(t("demo_banner", lang))
