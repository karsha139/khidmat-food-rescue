"""SQLite database connection, safe migrations, indexes, and audit logging."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from khidmat.config import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_NAME,
    DEFAULT_ADMIN_PASSWORD,
    get_db_path,
)
from khidmat.security import hash_password


def utc_or_local_now() -> str:
    """Return local ISO timestamp to seconds (matches pickup deadlines)."""
    return datetime.now().isoformat(timespec="seconds")


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys enabled."""
    target = Path(db_path) if db_path is not None else get_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.Error:
        pass
    return conn


@contextmanager
def transaction(db_path: Path | None = None, immediate: bool = False) -> Iterator[sqlite3.Connection]:
    """Context manager wrapping a single SQLite transaction."""
    conn = connect(db_path)
    try:
        if immediate:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r["name"] for r in rows}


def _add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    if column not in _existing_columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(db_path: Path | None = None, seed_admin: bool = True) -> Path:
    """Create tables, safely migrate legacy MVP columns, create indexes, and ensure admin."""
    target = Path(db_path) if db_path is not None else get_db_path()
    with transaction(target) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('Donor','Volunteer','Family','Admin')),
                phone TEXT DEFAULT '',
                area TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS donations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donor_id INTEGER NOT NULL,
                food_name TEXT NOT NULL,
                food_type TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                unit TEXT NOT NULL DEFAULT 'portions',
                description TEXT DEFAULT '',
                prep_info TEXT DEFAULT '',
                safety_notes TEXT DEFAULT '',
                location TEXT NOT NULL,
                pickup_by TEXT NOT NULL,
                pickup_deadline_iso TEXT,
                contact TEXT DEFAULT '',
                safety_confirmed INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'AVAILABLE'
                    CHECK(status IN ('AVAILABLE','CLAIMED','PICKED_UP','OUT_FOR_DELIVERY','DELIVERED','EXPIRED','CANCELLED')),
                volunteer_id INTEGER,
                matched_request_id INTEGER,
                cancelled_reason TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT,
                FOREIGN KEY(donor_id) REFERENCES users(id),
                FOREIGN KEY(volunteer_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS family_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                family_id INTEGER NOT NULL,
                request_type TEXT NOT NULL CHECK(request_type IN ('Food','Medical')),
                details TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity > 0),
                location TEXT NOT NULL,
                urgency TEXT NOT NULL CHECK(urgency IN ('High','Medium','Low')),
                notes TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK(status IN ('PENDING','UNDER_REVIEW','APPROVED','FULFILLED','REJECTED')),
                linked_donation_id INTEGER,
                admin_note TEXT DEFAULT '',
                reviewed_by INTEGER,
                fulfilled_by INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT,
                FOREIGN KEY(family_id) REFERENCES users(id),
                FOREIGN KEY(linked_donation_id) REFERENCES donations(id),
                FOREIGN KEY(reviewed_by) REFERENCES users(id),
                FOREIGN KEY(fulfilled_by) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS delivery_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donation_id INTEGER NOT NULL,
                volunteer_id INTEGER,
                actor_id INTEGER,
                actor_role TEXT DEFAULT '',
                old_status TEXT DEFAULT '',
                new_status TEXT DEFAULT '',
                status TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(donation_id) REFERENCES donations(id),
                FOREIGN KEY(volunteer_id) REFERENCES users(id),
                FOREIGN KEY(actor_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donation_id INTEGER NOT NULL,
                request_id INTEGER NOT NULL,
                score INTEGER NOT NULL DEFAULT 0,
                explanation TEXT NOT NULL,
                engine TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'SUGGESTED'
                    CHECK(review_status IN ('SUGGESTED','ACCEPTED','REJECTED')),
                reviewed_by INTEGER,
                review_note TEXT DEFAULT '',
                reviewed_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(donation_id, request_id),
                FOREIGN KEY(donation_id) REFERENCES donations(id),
                FOREIGN KEY(request_id) REFERENCES family_requests(id),
                FOREIGN KEY(reviewed_by) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id INTEGER,
                action TEXT NOT NULL,
                old_status TEXT DEFAULT '',
                new_status TEXT DEFAULT '',
                actor_id INTEGER,
                actor_role TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(actor_id) REFERENCES users(id)
            );
            """
        )

        # Safe additive migrations for older MVP khidmat.db files
        _add_column_if_missing(conn, "users", "phone", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "users", "area", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "users", "is_active", "INTEGER NOT NULL DEFAULT 1")
        _add_column_if_missing(conn, "users", "updated_at", "TEXT")

        _add_column_if_missing(conn, "donations", "unit", "TEXT NOT NULL DEFAULT 'portions'")
        _add_column_if_missing(conn, "donations", "prep_info", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "donations", "safety_notes", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "donations", "pickup_deadline_iso", "TEXT")
        _add_column_if_missing(conn, "donations", "contact", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "donations", "safety_confirmed", "INTEGER NOT NULL DEFAULT 1")
        _add_column_if_missing(conn, "donations", "matched_request_id", "INTEGER")
        _add_column_if_missing(conn, "donations", "cancelled_reason", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "donations", "updated_at", "TEXT")

        _add_column_if_missing(conn, "family_requests", "notes", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "family_requests", "linked_donation_id", "INTEGER")
        _add_column_if_missing(conn, "family_requests", "admin_note", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "family_requests", "reviewed_by", "INTEGER")
        _add_column_if_missing(conn, "family_requests", "fulfilled_by", "INTEGER")
        _add_column_if_missing(conn, "family_requests", "updated_at", "TEXT")

        _add_column_if_missing(conn, "delivery_events", "actor_id", "INTEGER")
        _add_column_if_missing(conn, "delivery_events", "actor_role", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "delivery_events", "old_status", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "delivery_events", "new_status", "TEXT DEFAULT ''")

        _add_column_if_missing(conn, "matches", "score", "INTEGER NOT NULL DEFAULT 0")
        _add_column_if_missing(conn, "matches", "review_status", "TEXT NOT NULL DEFAULT 'SUGGESTED'")
        _add_column_if_missing(conn, "matches", "reviewed_by", "INTEGER")
        _add_column_if_missing(conn, "matches", "review_note", "TEXT DEFAULT ''")
        _add_column_if_missing(conn, "matches", "reviewed_at", "TEXT")

        # Backfill new_status on legacy delivery_events if blank
        conn.execute(
            "UPDATE delivery_events SET new_status = status WHERE (new_status IS NULL OR new_status = '') AND status IS NOT NULL"
        )
        conn.execute(
            "UPDATE delivery_events SET actor_id = volunteer_id WHERE actor_id IS NULL AND volunteer_id IS NOT NULL"
        )

        # Helpful indexes for performance & integrity
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
            CREATE INDEX IF NOT EXISTS idx_users_active ON users(is_active);
            CREATE INDEX IF NOT EXISTS idx_donations_status ON donations(status);
            CREATE INDEX IF NOT EXISTS idx_donations_donor ON donations(donor_id);
            CREATE INDEX IF NOT EXISTS idx_donations_volunteer ON donations(volunteer_id);
            CREATE INDEX IF NOT EXISTS idx_donations_deadline ON donations(pickup_deadline_iso);
            CREATE INDEX IF NOT EXISTS idx_requests_family ON family_requests(family_id);
            CREATE INDEX IF NOT EXISTS idx_requests_status ON family_requests(status);
            CREATE INDEX IF NOT EXISTS idx_requests_type ON family_requests(request_type);
            CREATE INDEX IF NOT EXISTS idx_events_donation ON delivery_events(donation_id);
            CREATE INDEX IF NOT EXISTS idx_matches_donation ON matches(donation_id);
            CREATE INDEX IF NOT EXISTS idx_matches_request ON matches(request_id);
            CREATE INDEX IF NOT EXISTS idx_activity_created ON activity_logs(created_at);
            CREATE INDEX IF NOT EXISTS idx_activity_entity ON activity_logs(entity_type, entity_id);
            """
        )

        if seed_admin:
            existing_admin = conn.execute(
                "SELECT id FROM users WHERE role = 'Admin' LIMIT 1"
            ).fetchone()
            if not existing_admin:
                existing_email = conn.execute(
                    "SELECT id FROM users WHERE email = ?", (DEFAULT_ADMIN_EMAIL,)
                ).fetchone()
                if not existing_email:
                    pwd_hash, salt = hash_password(DEFAULT_ADMIN_PASSWORD)
                    ts = utc_or_local_now()
                    conn.execute(
                        """
                        INSERT INTO users (name, email, password_hash, salt, role, area, is_active, created_at, updated_at)
                        VALUES (?, ?, ?, ?, 'Admin', 'Headquarters', 1, ?, ?)
                        """,
                        (DEFAULT_ADMIN_NAME, DEFAULT_ADMIN_EMAIL, pwd_hash, salt, ts, ts),
                    )
    return target


def query_all(sql: str, params: tuple[Any, ...] = (), db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = connect(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def query_one(sql: str, params: tuple[Any, ...] = (), db_path: Path | None = None) -> dict[str, Any] | None:
    conn = connect(db_path)
    try:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def log_activity(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: int | None,
    action: str,
    old_status: str = "",
    new_status: str = "",
    actor_id: int | None = None,
    actor_role: str = "",
    reason: str = "",
) -> None:
    """Append an immutable audit log entry inside the caller's transaction."""
    conn.execute(
        """
        INSERT INTO activity_logs
            (entity_type, entity_id, action, old_status, new_status, actor_id, actor_role, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            entity_id,
            action,
            old_status or "",
            new_status or "",
            actor_id,
            actor_role or "",
            (reason or "").strip()[:500],
            utc_or_local_now(),
        ),
    )


def log_delivery_event(
    conn: sqlite3.Connection,
    donation_id: int,
    old_status: str,
    new_status: str,
    actor_id: int | None,
    actor_role: str,
    volunteer_id: int | None = None,
    note: str = "",
) -> None:
    """Record a donation lifecycle transition inside the caller's transaction."""
    conn.execute(
        """
        INSERT INTO delivery_events
            (donation_id, volunteer_id, actor_id, actor_role, old_status, new_status, status, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            donation_id,
            volunteer_id,
            actor_id,
            actor_role or "",
            old_status or "",
            new_status,
            new_status,
            (note or "").strip()[:500],
            utc_or_local_now(),
        ),
    )
