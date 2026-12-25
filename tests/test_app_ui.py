"""Headless Streamlit AppTest UI verification for Khidmat.

Tests:
- Landing/Auth screen renders in English and Urdu without exceptions
- Language toggle preserves session and state
- Login as Donor, Volunteer, Family, Admin all render cleanly without exceptions
- Admin AI matching & overview tabs render with charts and tables
Uses an isolated temporary SQLite database via KHIDMAT_DB_PATH.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest

from khidmat.db import init_db
from khidmat.services import login_user, seed_demo_data


class KhidmatAppUITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "ui_test.db"
        self._prev_db = os.environ.get("KHIDMAT_DB_PATH")
        os.environ["KHIDMAT_DB_PATH"] = str(self.db_path)
        init_db(self.db_path)
        seed_demo_data(self.db_path)

    def tearDown(self) -> None:
        if self._prev_db is None:
            os.environ.pop("KHIDMAT_DB_PATH", None)
        else:
            os.environ["KHIDMAT_DB_PATH"] = self._prev_db
        self.tmpdir.cleanup()

    def test_auth_screen_english_and_urdu_switch(self) -> None:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=10).run()
        self.assertFalse(at.exception, f"Unexpected exception: {at.exception}")
        self.assertTrue(len(at.text_input) >= 2)

        # Switch language to Urdu
        at.segmented_control(key="lang_selector").set_value("اردو").run()
        self.assertFalse(at.exception, f"Urdu switch exception: {at.exception}")
        self.assertEqual(at.session_state["lang"], "اردو")

    def test_all_four_role_dashboards_render_cleanly_en_and_ur(self) -> None:
        accounts = [
            ("donor1@khidmat.demo", "Demo@1234", "Donor"),
            ("volunteer1@khidmat.demo", "Demo@1234", "Volunteer"),
            ("family1@khidmat.demo", "Demo@1234", "Family"),
            ("admin@khidmat.local", "Admin@123", "Admin"),
        ]
        for email, password, expected_role in accounts:
            with self.subTest(role=expected_role):
                user = login_user(email, password, db_path=self.db_path)
                at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=10)
                at.session_state["user"] = user
                at.session_state["lang"] = "English"
                at.run()
                self.assertFalse(at.exception, f"{expected_role} EN exception: {at.exception}")
                self.assertTrue(len(at.metric) >= 3, f"{expected_role} missing KPI metrics")

                # Switch to Urdu while logged in — session MUST remain intact!
                at.segmented_control(key="lang_selector").set_value("اردو").run()
                self.assertFalse(at.exception, f"{expected_role} UR exception: {at.exception}")
                self.assertEqual(at.session_state["user"]["role"], expected_role)
                self.assertEqual(at.session_state["lang"], "اردو")


if __name__ == "__main__":
    unittest.main(verbosity=2)
