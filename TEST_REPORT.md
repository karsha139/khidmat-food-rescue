# Khidmat v2.0 — Test & Verification Report

**Date:** 2026-12-25  
**Environment:** Windows PowerShell · Python 3.13.7 · Streamlit 1.69.0 · SQLite (stdlib)  
**Pre-change backup:** `C:\Users\hp\Downloads\khidmat_rapid_mvp\backups\backup_20261225_034434`

---

## 1. Automated Test Suite (`python -m unittest discover -s tests -v`)

All **12 / 12** tests passed against isolated temporary SQLite databases (no live database was modified or reset):

| Test | Category | Result |
|---|---|---|
| `test_all_python_files_compile` | Static compile check across `app.py`, `khidmat/`, `scripts/` | PASS |
| `test_translations_complete_and_matching_keys` | EN/UR dictionary key parity & non-empty strings | PASS |
| `test_legacy_mvp_db_migration_preserves_records` | Safe additive migration + transparent PBKDF2 180k → 600k upgrade | PASS |
| `test_auth_validations_and_no_secrets_leaked` | Input validation, duplicate email, invalid login, Admin self-reg block, no hash/salt exposure | PASS |
| `test_rbac_enforcement_and_suspension` | Backend RBAC block, self-suspend protection, suspended user login rejection | PASS |
| `test_donation_lifecycle_atomic_claim_and_status_order` | Past-deadline/unsafe food block, concurrent claim race (ThreadPoolExecutor), owner check, strict transition order, full `delivery_events` audit | PASS |
| `test_auto_expiry_and_cancel_audit` | Deadline auto-expiry, expired claim block, mandatory cancel reason & audit trail | PASS |
| `test_family_privacy_and_medical_separation` | Family isolation, medical≠food link block, ordered request lifecycle, verified fulfillment requirement | PASS |
| `test_hybrid_ai_matching_and_gemini_fallbacks` | No-key Python engine, medical exclusion, partial qty cap, bad JSON/hallucinated ID/bool rejection, simulated API failure fallback, Accept review without auto-fulfill | PASS |
| `test_seed_demo_and_admin_stats` | Idempotent fictional seeding & admin KPI aggregation | PASS |
| `test_auth_screen_english_and_urdu_switch` | AppTest headless UI: Auth page EN + UR switch | PASS |
| `test_all_four_role_dashboards_render_cleanly_en_and_ur` | AppTest headless UI: Donor, Volunteer, Family, Admin in EN & UR with session preserved | PASS |

---

## 2. Live Runtime Verification (Streamlit Agent API)

Ran `python -m streamlit run app.py --server.headless=true --server.address=127.0.0.1 --server.port=8766 --server.enableAgentApi=true` against a temporary database (`.tmp_agent_test.db`, removed after verification):

- Auth landing screen (EN & UR): `status=ready`, `0` exceptions.
- Admin sign-in + fictional demo data seeding: `status=ready`, `0` exceptions, `12` KPI metrics, `4` ECharts charts.
- Admin AI matching trigger (`ai_run_btn`): `status=ready`, `0` exceptions, returned `Match score: 83/100 · Python rule engine` for Request #1.
- Admin language switch to Urdu while logged in: session preserved, `12` metrics rendered, `0` exceptions.
- Donor, Volunteer, Family sign-in & logout flows: `status=ready`, `0` exceptions.
- Server console log after font config fix: **0 warnings, 0 errors, 0 tracebacks**.

---

## 3. Browser Visual QA & Screenshots

Inspected live in Chromium via the browser inspector at `http://127.0.0.1:8766`:

- **Desktop (1280×800) English Auth Page:** Verified forest green `#123B32` hero with gold `#B89552` top bar, dark green `#102A24` sidebar, 3 pillar cards, Sign in / Create account tabs, and no horizontal overflow.
- **Desktop (1280×800) Urdu RTL Mode:** Verified right-aligned headings/cards, crisp Urdu glyphs, reversed two-column layout, mirrored password eye icon, and intact sidebar.
- **Desktop (1280×800) Admin Overview & AI Matching:** Saved screenshots to:
  - `screenshots/admin_ai_matching_desktop.png`
  - `screenshots/admin_overview_charts_desktop.png`

---

## 4. Issues Caught & Fixed During Verification

1. **Multi-font URL in `.streamlit/config.toml`:** Server log reported `StreamlitInvalidThemeOptionError: The source URL specified in the font property of config.toml contains multiple fonts.` Fixed by keeping `Inter` only in `config.toml` and importing `Noto Sans Arabic` cleanly in `khidmat/ui/theme.py` for Urdu mode. Confirmed 0 server errors afterward.
2. **Donut chart label/legend overlap:** Outer slice labels collided with the bottom legend on `Donations by category`. Updated `donut_chart_echarts` to render centered inside-slice percentage labels (`{d}%`) with dark text outline and non-paginated bottom legend.
3. **Narrow-viewport sidebar overlay:** Changed `initial_sidebar_state="auto"` in `app.py` so narrow/mobile viewports start with the sidebar collapsed instead of covering the hero content.

---

## 5. What Was Not Tested Live (and Why)

- **Live Gemini API HTTP call:** No `GEMINI_API_KEY` was configured in this environment. Payload sanitization, JSON/ID validation, and API-failure fallback were thoroughly verified via unit tests and mocking.
- **Final 1-line legend wrap tweak (`legend.bottom = 0`):** Verified with `py_compile` and the test suite; not re-screenshotted in the browser after removing `type: "scroll"`.
- **Static linter/type-checker (`ruff`/`mypy`/`ty`):** Not installed in the current Python environment; all modules pass `py_compile`.
