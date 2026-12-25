"""Optional CLI script to seed fictional demo data into Khidmat's SQLite database."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from khidmat.db import init_db
from khidmat.services import seed_demo_data


def main() -> None:
    db_path = init_db()
    counts = seed_demo_data(db_path)
    print(f"Database ready: {db_path}")
    print(f"Added fictional records: {counts}")
    print("Demo accounts (password for non-admin demo accounts: Demo@1234):")
    print("  Donor:     donor1@khidmat.demo")
    print("  Volunteer: volunteer1@khidmat.demo")
    print("  Family:    family1@khidmat.demo")
    print("  Admin:     admin@khidmat.local / Admin@123")


if __name__ == "__main__":
    main()
