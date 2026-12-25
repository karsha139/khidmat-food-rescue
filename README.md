# Khidmat — AI-Powered Food Rescue & Community Welfare

Khidmat connects surplus food donors, volunteers, families seeking assistance, and administrators in one coordinated, privacy-first Streamlit + SQLite platform with **English and Urdu (RTL)** support and **explainable hybrid AI matching**.

> **Hackathon Demonstration Notice:** Use fictional data only. Do **not** enter real medical records or sensitive personal information. Medical assistance requests follow a separate review workflow and are **never** matched to or fulfilled by food donations.

---

## Features

- **Four role-based dashboards** with server-side authorization checks on every action:
  - **Donor:** Publish surplus food with category, unit, prep/expiry info, storage notes, pickup deadline, optional private contact, and mandatory safety declaration. Track pickups, cancel with audit reason, and view history.
  - **Volunteer:** Search and filter available pickups, claim atomically (prevents duplicate claims), view private pickup contact only for assigned deliveries, and advance deliveries strictly in order (`CLAIMED → PICKED_UP → OUT_FOR_DELIVERY → DELIVERED`).
  - **Family:** Submit private Food or Medical requests with urgency and notes. Families see only their own requests and status history.
  - **Admin:** Six tabs — **Overview** (KPIs + Apache ECharts analytics), **Donations** (search, filter, cancel with audit log), **Family Requests** (search, filter, ordered review, verified fulfillment), **Users** (search, filter, suspend/reactivate with safeguards, never shows password hashes), **AI Matching** (hybrid engine + Accept/Reject review), and **Activity & Delivery History**.
- **Hybrid AI Matching (zero required API keys):**
  - Always runs a deterministic Python rule engine considering urgency, quantity fit (capped at available quantity), area proximity, review readiness, category preference, and safety notes.
  - Optional Gemini re-ranking when `GEMINI_API_KEY` is set. Sends **zero PII** (no names, emails, or contacts). Validates JSON and candidate IDs; falls back cleanly to Python on any failure.
  - Admins review and Accept/Reject every suggestion — AI or delivery alone never fulfills a request.
- **Database safety & migrations:**
  - SQLite with foreign keys, WAL mode, indexes, parameterized queries, and immutable `activity_logs` + `delivery_events`.
  - Safe additive migrations preserve existing records when upgrading older MVP `khidmat.db` files.
  - Password hashing uses PBKDF2-HMAC-SHA256 (600,000 iterations) with automatic transparent upgrade from legacy 180k hashes on login.
- **Complete English & Urdu (RTL) support:**
  - Single central dictionary (`khidmat/i18n.py`) with 100% key parity verified by automated tests.
  - Switching languages preserves your active login session and state.

---

## Quick Start (Windows PowerShell)

### 1. Prerequisites
- Python **3.10+** (tested on Python 3.13)

### 2. Install dependencies
```powershell
cd C:\Users\hp\Downloads\khidmat_rapid_mvp\Khidmat
python -m pip install -r requirements.txt
```

### 3. Optional: Configure environment variables
Copy `.env.example` to see available optional variables (never commit real API keys):
```powershell
# Optional Gemini AI re-ranking (leave unset to use the local Python engine)
$env:GEMINI_API_KEY = "YOUR_KEY"
$env:GEMINI_MODEL = "gemini-2.5-flash"

# Optional custom DB path
$env:KHIDMAT_DB_PATH = "khidmat.db"
```

### 4. Initialize database & optional fictional demo data
`khidmat.db` is created automatically on first app launch with the demo admin account. To pre-populate realistic fictional donors, volunteers, families, donations, and requests for a walkthrough:
```powershell
python scripts/seed_demo.py
```
(You can also click **Load fictional demo data** inside the Admin Overview tab when the database is empty.)

### 5. Run the application
```powershell
python -m streamlit run app.py
```
Open the local URL shown in your terminal (typically `http://localhost:8501`).

---

## Demo Accounts (Fictional Walkthrough)

| Role | Email | Password |
|---|---|---|
| **Admin** | `admin@khidmat.local` | `Admin@123` |
| **Donor** *(after seeding)* | `donor1@khidmat.demo` | `Demo@1234` |
| **Volunteer** *(after seeding)* | `volunteer1@khidmat.demo` | `Demo@1234` |
| **Family** *(after seeding)* | `family1@khidmat.demo` | `Demo@1234` |

> Override the default admin credentials via `KHIDMAT_ADMIN_EMAIL` and `KHIDMAT_ADMIN_PASSWORD` before any public deployment.

---

## Running Automated Tests

All tests use isolated temporary SQLite databases and never touch your live `khidmat.db`:
```powershell
python -m unittest discover -s tests -v
```

---

## Project Structure

```text
Khidmat/
├── .streamlit/config.toml     # Khidmat forest green & gold theme
├── .env.example               # Safe environment variable template
├── app.py                     # Streamlit entrypoint & role router
├── khidmat/
│   ├── config.py              # Constants, lifecycles, transitions, palette
│   ├── db.py                  # SQLite schema, safe migrations, audit logging
│   ├── i18n.py                # Central English & Urdu (RTL) dictionary
│   ├── matching.py            # Hybrid Python + optional Gemini matching engine
│   ├── security.py            # PBKDF2-SHA256 hashing & input validation
│   ├── services.py            # RBAC-enforced domain services
│   └── ui/                    # Theme CSS (RTL), shared components, 5 views
├── scripts/seed_demo.py       # Idempotent fictional demo data seeder
├── tests/
│   ├── test_core.py           # Static, i18n, DB, migration, auth, RBAC, lifecycle & AI tests
│   └── test_app_ui.py         # Headless Streamlit AppTest UI tests (EN & UR)
├── requirements.txt
└── TEST_REPORT.md             # Executed verification results & limitations
```

---

## Troubleshooting

- **`streamlit` is not recognized:** Use `python -m streamlit run app.py` instead of `streamlit run app.py`.
- **`database is locked`:** Close any extra Python/SQLite viewer processes accessing `khidmat.db`. WAL mode and a 10-second busy timeout are enabled automatically.
- **Gemini API fails or no key:** This is handled gracefully — Khidmat automatically falls back to its local deterministic Python matching engine.
- **Urdu font appearance:** Google Fonts (`Noto Sans Arabic`) are loaded when online; offline Windows systems fall back to built-in Arabic/Urdu system fonts with RTL layout preserved.
- **Port already in use:** Run with `--server.port 8502`.

---

## Known Limitations & Future Improvements

- Local SQLite deployment is designed for hackathon demos and small pilots; production deployments should migrate to PostgreSQL, HTTPS termination, rate limiting, CSRF/session-token rotation, and automated encrypted backups.
- Pickup locations currently match using normalized text and token overlap; adding geocoding/map distance scoring (`st.map` / `st.pydeck_chart`) would improve logistics accuracy.
- Email/SMS notifications for pickup claims and family request approvals are not wired up yet.
