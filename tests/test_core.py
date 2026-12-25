"""Comprehensive automated tests for Khidmat backend, DB, security, lifecycles & AI.

Runs with stdlib unittest OR pytest:
    python -m unittest discover -s tests -v
All tests use isolated temporary SQLite databases — never touch khidmat.db.
"""

from __future__ import annotations

import hashlib
import os
import py_compile
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from khidmat.db import init_db, query_all, query_one
from khidmat.i18n import TRANSLATIONS
from khidmat.matching import (
    _validate_gemini_payload,
    generate_matches_for_donation,
    review_match,
    rule_based_match,
)
from khidmat.services import (
    ServiceError,
    advance_donation_status,
    cancel_donation,
    claim_donation,
    create_donation,
    create_family_request,
    expire_overdue_donations,
    get_admin_stats,
    list_all_users_admin,
    list_requests_for_family,
    login_user,
    register_user,
    seed_demo_data,
    set_user_active_status,
    update_request_status,
)


class KhidmatStaticAndI18nTests(unittest.TestCase):
    def test_all_python_files_compile(self) -> None:
        py_files = list((ROOT / "khidmat").rglob("*.py")) + [ROOT / "app.py", ROOT / "scripts" / "seed_demo.py"]
        self.assertGreaterEqual(len(py_files), 10)
        for path in py_files:
            with self.subTest(file=str(path)):
                py_compile.compile(str(path), doraise=True)

    def test_translations_complete_and_matching_keys(self) -> None:
        en_keys = set(TRANSLATIONS["English"].keys())
        ur_keys = set(TRANSLATIONS["اردو"].keys())
        self.assertEqual(en_keys - ur_keys, set(), "Missing Urdu translation keys")
        self.assertEqual(ur_keys - en_keys, set(), "Extra Urdu translation keys not in English")
        for lang, table in TRANSLATIONS.items():
            for k, v in table.items():
                self.assertTrue(v.strip(), f"Empty translation for {lang}.{k}")


class KhidmatDatabaseAndWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_khidmat.db"
        init_db(self.db_path)
        self.admin = login_user("admin@khidmat.local", "Admin@123", db_path=self.db_path)
        self.donor = register_user("Test Donor", "donor@test.local", "Pass1234!", "Pass1234!", "Donor", True, "03001112222", "Saddar, Karachi", db_path=self.db_path)
        self.vol1 = register_user("Vol One", "vol1@test.local", "Pass1234!", "Pass1234!", "Volunteer", True, "", "Saddar, Karachi", db_path=self.db_path)
        self.vol2 = register_user("Vol Two", "vol2@test.local", "Pass1234!", "Pass1234!", "Volunteer", True, "", "Clifton, Karachi", db_path=self.db_path)
        self.fam1 = register_user("Family One", "fam1@test.local", "Pass1234!", "Pass1234!", "Family", True, "", "Saddar, Karachi", db_path=self.db_path)
        self.fam2 = register_user("Family Two", "fam2@test.local", "Pass1234!", "Pass1234!", "Family", True, "", "Clifton, Karachi", db_path=self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _future(self, hours: int = 6) -> datetime:
        return datetime.now() + timedelta(hours=hours)

    def test_legacy_mvp_db_migration_preserves_records(self) -> None:
        legacy_db = Path(self.tmpdir.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_db))
        conn.executescript(
            """
            CREATE TABLE users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, salt TEXT NOT NULL,
                role TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE donations(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donor_id INTEGER NOT NULL, food_name TEXT NOT NULL,
                food_type TEXT NOT NULL, quantity INTEGER NOT NULL,
                description TEXT, location TEXT NOT NULL, pickup_by TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'AVAILABLE', volunteer_id INTEGER,
                created_at TEXT NOT NULL
            );
            """
        )
        salt = "abcd1234"
        legacy_hash = hashlib.pbkdf2_hmac("sha256", b"Legacy@123", salt.encode(), 180000).hex()
        conn.execute(
            "INSERT INTO users(name,email,password_hash,salt,role,created_at) VALUES(?,?,?,?,?,?)",
            ("Legacy User", "legacy@test.local", legacy_hash, salt, "Donor", "2026-01-01T00:00:00"),
        )
        conn.execute(
            "INSERT INTO donations(donor_id,food_name,food_type,quantity,description,location,pickup_by,status,created_at) VALUES(1,'Rice','Vegetarian',12,'Fresh','Saddar','2026-12-30','AVAILABLE','2026-01-01T00:00:00')"
        )
        conn.commit()
        conn.close()

        init_db(legacy_db)
        user = login_user("legacy@test.local", "Legacy@123", db_path=legacy_db)
        self.assertEqual(user["role"], "Donor")
        self.assertNotIn("password_hash", user)
        # Confirm transparent password hash upgrade to 600k format
        row = query_one("SELECT password_hash FROM users WHERE email='legacy@test.local'", db_path=legacy_db)
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$600000$"))
        # Confirm existing donation preserved
        don = query_one("SELECT food_name, unit FROM donations WHERE id=1", db_path=legacy_db)
        self.assertEqual(don["food_name"], "Rice")
        self.assertEqual(don["unit"], "portions")

    def test_auth_validations_and_no_secrets_leaked(self) -> None:
        with self.assertRaises(ServiceError) as ctx:
            register_user("A", "bad-email", "Pass1234", "Pass1234", "Donor", True, db_path=self.db_path)
        self.assertEqual(ctx.exception.key, "err_name_required")

        with self.assertRaises(ServiceError):
            register_user("Bob", "bob@test.local", "short1", "short1", "Donor", True, db_path=self.db_path)

        with self.assertRaises(ServiceError):
            register_user("Eve", "eve@test.local", "Pass1234", "Pass1234", "Admin", True, db_path=self.db_path)

        with self.assertRaises(ServiceError):
            register_user("Dup", "donor@test.local", "Pass1234", "Pass1234", "Donor", True, db_path=self.db_path)

        with self.assertRaises(ServiceError) as ctx2:
            login_user("donor@test.local", "WrongPassword", db_path=self.db_path)
        self.assertEqual(ctx2.exception.key, "err_invalid_credentials")

        self.assertNotIn("password_hash", self.donor)
        self.assertNotIn("salt", self.donor)

        users_list = list_all_users_admin(self.admin, db_path=self.db_path)
        for u in users_list:
            self.assertNotIn("password_hash", u)
            self.assertNotIn("salt", u)

    def test_rbac_enforcement_and_suspension(self) -> None:
        with self.assertRaises(ServiceError) as ctx:
            list_all_users_admin(self.donor, db_path=self.db_path)
        self.assertEqual(ctx.exception.key, "unauthorized")

        with self.assertRaises(ServiceError):
            set_user_active_status(self.admin, self.admin["id"], False, "self", db_path=self.db_path)

        set_user_active_status(self.admin, self.vol2["id"], False, "Policy check", db_path=self.db_path)
        with self.assertRaises(ServiceError) as ctx2:
            login_user("vol2@test.local", "Pass1234!", db_path=self.db_path)
        self.assertEqual(ctx2.exception.key, "account_suspended")

    def test_donation_lifecycle_atomic_claim_and_status_order(self) -> None:
        # Reject past deadline
        with self.assertRaises(ServiceError):
            create_donation(self.donor, "Old Food", "Vegetarian", 5, "meals", "", "", "", "Saddar", datetime.now() - timedelta(hours=1), "", True, db_path=self.db_path)
        # Reject missing safety confirmation
        with self.assertRaises(ServiceError):
            create_donation(self.donor, "Safe Food", "Vegetarian", 5, "meals", "", "", "", "Saddar", self._future(), "", False, db_path=self.db_path)

        did = create_donation(self.donor, "Biryani", "Non-Vegetarian", 20, "meals", "Fresh", "Now", "Hot box", "Saddar, Karachi", self._future(), "0300-1112222", True, db_path=self.db_path)

        # Simulate concurrent claim race between two volunteers
        def try_claim(vol):
            try:
                claim_donation(vol, did, db_path=self.db_path)
                return "ok"
            except ServiceError:
                return "fail"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(try_claim, [self.vol1, self.vol2]))
        self.assertEqual(sorted(results), ["fail", "ok"])

        don = query_one("SELECT volunteer_id, status FROM donations WHERE id = ?", (did,), db_path=self.db_path)
        winner = self.vol1 if don["volunteer_id"] == self.vol1["id"] else self.vol2
        loser = self.vol2 if winner["id"] == self.vol1["id"] else self.vol1

        # Loser cannot update winner's delivery
        with self.assertRaises(ServiceError) as ctx_auth:
            advance_donation_status(loser, did, "PICKED_UP", db_path=self.db_path)
        self.assertEqual(ctx_auth.exception.key, "unauthorized")

        # Winner cannot skip directly to DELIVERED
        with self.assertRaises(ServiceError) as ctx_skip:
            advance_donation_status(winner, did, "DELIVERED", db_path=self.db_path)
        self.assertEqual(ctx_skip.exception.key, "err_invalid_transition")

        # Valid step-by-step delivery
        advance_donation_status(winner, did, "PICKED_UP", "Picked up", db_path=self.db_path)
        advance_donation_status(winner, did, "OUT_FOR_DELIVERY", "En route", db_path=self.db_path)
        advance_donation_status(winner, did, "DELIVERED", "Handed over", db_path=self.db_path)

        events = query_all("SELECT old_status, new_status FROM delivery_events WHERE donation_id = ? ORDER BY id", (did,), db_path=self.db_path)
        self.assertEqual(
            [(e["old_status"], e["new_status"]) for e in events],
            [("", "AVAILABLE"), ("AVAILABLE", "CLAIMED"), ("CLAIMED", "PICKED_UP"), ("PICKED_UP", "OUT_FOR_DELIVERY"), ("OUT_FOR_DELIVERY", "DELIVERED")],
        )

    def test_auto_expiry_and_cancel_audit(self) -> None:
        did = create_donation(self.donor, "Fresh Pasta", "Vegetarian", 8, "portions", "", "", "", "Saddar", self._future(1), "", True, db_path=self.db_path)
        # Simulate deadline passed 2 hours later
        expired_n = expire_overdue_donations(self.db_path, now_dt=datetime.now() + timedelta(hours=3))
        self.assertEqual(expired_n, 1)
        don = query_one("SELECT status FROM donations WHERE id = ?", (did,), db_path=self.db_path)
        self.assertEqual(don["status"], "EXPIRED")

        # Cannot claim expired donation
        with self.assertRaises(ServiceError):
            claim_donation(self.vol1, did, db_path=self.db_path)

        # Cancel workflow requires reason & logs audit record
        did2 = create_donation(self.donor, "Cake", "Bakery", 4, "packages", "", "", "", "Saddar", self._future(5), "", True, db_path=self.db_path)
        with self.assertRaises(ServiceError):
            cancel_donation(self.donor, did2, "", db_path=self.db_path)
        cancel_donation(self.donor, did2, "Already shared locally", db_path=self.db_path)
        don2 = query_one("SELECT status, cancelled_reason FROM donations WHERE id = ?", (did2,), db_path=self.db_path)
        self.assertEqual(don2["status"], "CANCELLED")
        self.assertEqual(don2["cancelled_reason"], "Already shared locally")

    def test_family_privacy_and_medical_separation(self) -> None:
        r1 = create_family_request(self.fam1, "Food", "Dinner meals", 5, "Saddar, Karachi", "High", db_path=self.db_path)
        r_med = create_family_request(self.fam1, "Medical", "Clinic voucher", 1, "Saddar, Karachi", "High", db_path=self.db_path)
        create_family_request(self.fam2, "Food", "Breakfast", 3, "Clifton, Karachi", "Low", db_path=self.db_path)

        # Family privacy: fam1 sees only its own 2 requests
        fam1_reqs = list_requests_for_family(self.fam1, db_path=self.db_path)
        self.assertEqual(len(fam1_reqs), 2)
        fam2_reqs = list_requests_for_family(self.fam2, db_path=self.db_path)
        self.assertEqual(len(fam2_reqs), 1)

        did = create_donation(self.donor, "Meals", "Vegetarian", 10, "meals", "", "", "Sealed", "Saddar, Karachi", self._future(), "", True, db_path=self.db_path)

        # Medical request cannot be linked to food donation
        update_request_status(self.admin, r_med, "UNDER_REVIEW", "Checking", db_path=self.db_path)
        with self.assertRaises(ServiceError) as ctx_med:
            update_request_status(self.admin, r_med, "APPROVED", "Bad link", linked_donation_id=did, db_path=self.db_path)
        self.assertEqual(ctx_med.exception.key, "err_medical_food_link")

        # Request lifecycle requires order and verification to fulfill
        with self.assertRaises(ServiceError):
            update_request_status(self.admin, r1, "FULFILLED", "Skip", verified_fulfillment=True, db_path=self.db_path)

        update_request_status(self.admin, r1, "UNDER_REVIEW", "Reviewing", db_path=self.db_path)
        update_request_status(self.admin, r1, "APPROVED", "Approved", linked_donation_id=did, db_path=self.db_path)
        with self.assertRaises(ServiceError):
            update_request_status(self.admin, r1, "FULFILLED", "Missing checkbox", verified_fulfillment=False, db_path=self.db_path)
        update_request_status(self.admin, r1, "FULFILLED", "Verified received", verified_fulfillment=True, db_path=self.db_path)

    def test_hybrid_ai_matching_and_gemini_fallbacks(self) -> None:
        did = create_donation(self.donor, "Veg Daal Chawal", "Vegetarian", 10, "meals", "", "", "Sealed hot boxes", "Saddar, Karachi", self._future(4), "", True, db_path=self.db_path)
        r_best = create_family_request(self.fam1, "Food", "Vegetarian dinner meals", 6, "Saddar, Karachi", "High", db_path=self.db_path)
        r_med = create_family_request(self.fam1, "Medical", "Clinic visit support", 1, "Saddar, Karachi", "High", db_path=self.db_path)
        r_far_big = create_family_request(self.fam2, "Food", "Need 50 boxes", 50, "North Nazimabad", "Low", db_path=self.db_path)

        # Without API key -> Python rule engine works, excludes medical, caps partial qty
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            res = generate_matches_for_donation(self.admin, did, use_gemini=True, db_path=self.db_path)
        self.assertEqual(res["engine"], "Python rule engine")
        cand_ids = [c["request_id"] for c in res["candidates"]]
        self.assertIn(r_best, cand_ids)
        self.assertNotIn(r_med, cand_ids)
        self.assertEqual(res["top_match"]["request_id"], r_best)
        far_cand = next(c for c in res["candidates"] if c["request_id"] == r_far_big)
        self.assertEqual(far_cand["recommended_quantity"], 10)  # never exceeds available

        # Invalid Gemini JSON & hallucinated candidate ID rejected
        self.assertIsNone(_validate_gemini_payload("not json", {r_best}))
        self.assertIsNone(_validate_gemini_payload('{"request_id": 99999, "reason": "bad id"}', {r_best}))
        self.assertIsNone(_validate_gemini_payload('{"request_id": true, "reason": "bool"}', {r_best}))
        self.assertIsNotNone(_validate_gemini_payload(f'{{"request_id": {r_best}, "reason": "Best fit."}}', {r_best}))

        # Simulated Gemini API failure -> falls back cleanly
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}, clear=False):
            with patch("khidmat.matching.call_gemini_reranker", return_value=None):
                res_fb = generate_matches_for_donation(self.admin, did, use_gemini=True, db_path=self.db_path)
        self.assertTrue(res_fb["fallback_used"])
        self.assertEqual(res_fb["engine"], "Python fallback")

        # Expired/cancelled donation returns no matches
        don_expired = {"id": 99, "status": "EXPIRED", "quantity": 10, "location": "Saddar"}
        self.assertEqual(rule_based_match(don_expired, [{"id": 1, "request_type": "Food", "status": "PENDING", "quantity": 5, "location": "Saddar", "urgency": "High"}]), [])

        # Admin review match links donation & request without fulfilling
        match_id = res_fb["top_match"]["match_id"]
        review_match(self.admin, match_id, "ACCEPTED", "Approved link", db_path=self.db_path)
        req_after = query_one("SELECT status, linked_donation_id FROM family_requests WHERE id = ?", (r_best,), db_path=self.db_path)
        self.assertEqual(req_after["status"], "PENDING")  # not auto-fulfilled!
        self.assertEqual(req_after["linked_donation_id"], did)

    def test_seed_demo_and_admin_stats(self) -> None:
        seed_demo_data(self.db_path)
        stats = get_admin_stats(self.admin, db_path=self.db_path)
        self.assertGreaterEqual(stats["total_users"], 8)
        self.assertGreaterEqual(stats["total_donations"], 5)
        self.assertGreaterEqual(stats["total_requests"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
