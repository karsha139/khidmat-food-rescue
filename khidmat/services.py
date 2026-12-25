"""Domain services with strict role/ownership authorization and audit logging."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from khidmat.config import (
    ADMIN_DONATION_TRANSITIONS,
    ADMIN_REQUEST_TRANSITIONS,
    FOOD_CATEGORIES,
    MAX_CONTACT_LEN,
    MAX_LOCATION_LEN,
    MAX_NAME_LEN,
    MAX_TEXT_LEN,
    QUANTITY_UNITS,
    REQUEST_TYPES,
    URGENCY_LEVELS,
    VOLUNTEER_DELIVERY_TRANSITIONS,
)
from khidmat.db import (
    log_activity,
    log_delivery_event,
    query_all,
    query_one,
    transaction,
    utc_or_local_now,
)
from khidmat.security import (
    clean_text,
    hash_password,
    sanitize_user,
    validate_donation_input,
    validate_registration,
    validate_request_input,
    verify_password,
)


class ServiceError(Exception):
    """Domain error carrying an i18n message key safe to display to users."""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


def _require_active_actor(
    conn: sqlite3.Connection,
    actor: dict[str, Any] | None,
    allowed_roles: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    if not actor or not actor.get("id"):
        raise ServiceError("session_expired")
    row = conn.execute(
        "SELECT id, name, email, role, phone, area, is_active FROM users WHERE id = ?",
        (int(actor["id"]),),
    ).fetchone()
    if not row:
        raise ServiceError("session_expired")
    if not row["is_active"]:
        raise ServiceError("account_suspended")
    if allowed_roles and row["role"] not in allowed_roles:
        raise ServiceError("unauthorized")
    return dict(row)


# -------------------- AUTHENTICATION --------------------

def register_user(
    name: str,
    email: str,
    password: str,
    confirm_password: str,
    role: str,
    accepted_terms: bool,
    phone: str = "",
    area: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    err = validate_registration(name, email, password, confirm_password, role, accepted_terms)
    if err:
        raise ServiceError(err)

    clean_name = clean_text(name, MAX_NAME_LEN)
    clean_email = email.strip().lower()
    clean_phone = clean_text(phone, MAX_CONTACT_LEN)
    clean_area = clean_text(area, MAX_LOCATION_LEN)
    pwd_hash, salt = hash_password(password)
    ts = utc_or_local_now()

    try:
        with transaction(db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO users (name, email, password_hash, salt, role, phone, area, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (clean_name, clean_email, pwd_hash, salt, role, clean_phone, clean_area, ts, ts),
            )
            uid = int(cur.lastrowid)
            log_activity(conn, "user", uid, "REGISTER", "", "ACTIVE", uid, role, "Self-registration")
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return sanitize_user(row)
    except sqlite3.IntegrityError as exc:
        raise ServiceError("err_email_exists") from exc


def login_user(email: str, password: str, db_path: Path | None = None) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        raise ServiceError("err_invalid_credentials")

    with transaction(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
        if not row:
            raise ServiceError("err_invalid_credentials")
        ok, needs_rehash = verify_password(password, row["salt"], row["password_hash"])
        if not ok:
            raise ServiceError("err_invalid_credentials")
        if not row["is_active"]:
            raise ServiceError("account_suspended")
        if needs_rehash:
            new_hash, new_salt = hash_password(password)
            conn.execute(
                "UPDATE users SET password_hash = ?, salt = ?, updated_at = ? WHERE id = ?",
                (new_hash, new_salt, utc_or_local_now(), row["id"]),
            )
        log_activity(conn, "user", int(row["id"]), "LOGIN", "", "AUTHENTICATED", int(row["id"]), row["role"])
        return sanitize_user(row)


def refresh_session_user(user_id: int, db_path: Path | None = None) -> dict[str, Any] | None:
    """Re-read user from DB (strips secrets; returns None if missing/suspended)."""
    row = query_one(
        "SELECT id, name, email, role, phone, area, is_active, created_at, updated_at FROM users WHERE id = ?",
        (int(user_id),),
        db_path=db_path,
    )
    if not row or not row.get("is_active"):
        return None
    return row


# -------------------- AUTOMATIC EXPIRY --------------------

def _parse_deadline(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d %b %Y, %I:%M %p"):
        try:
            if fmt is None:
                return datetime.fromisoformat(raw.replace("Z", ""))
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def expire_overdue_donations(db_path: Path | None = None, now_dt: datetime | None = None) -> int:
    """Transition any AVAILABLE donations whose pickup deadline has passed to EXPIRED."""
    ref = now_dt or datetime.now()
    expired_count = 0
    with transaction(db_path, immediate=True) as conn:
        rows = conn.execute(
            """
            SELECT id, pickup_deadline_iso, pickup_by, status
            FROM donations
            WHERE status = 'AVAILABLE'
            """
        ).fetchall()
        for r in rows:
            dl = _parse_deadline(r["pickup_deadline_iso"] or r["pickup_by"])
            if dl is not None and dl <= ref:
                cur = conn.execute(
                    """
                    UPDATE donations
                    SET status = 'EXPIRED', updated_at = ?
                    WHERE id = ? AND status = 'AVAILABLE'
                    """,
                    (utc_or_local_now(), r["id"]),
                )
                if cur.rowcount:
                    expired_count += 1
                    log_delivery_event(
                        conn, int(r["id"]), "AVAILABLE", "EXPIRED", None, "System", None, "Deadline passed"
                    )
                    log_activity(
                        conn,
                        "donation",
                        int(r["id"]),
                        "AUTO_EXPIRE",
                        "AVAILABLE",
                        "EXPIRED",
                        None,
                        "System",
                        "Pickup deadline passed",
                    )
    return expired_count


# -------------------- DONATIONS --------------------

def create_donation(
    actor: dict[str, Any],
    food_name: str,
    food_type: str,
    quantity: int,
    unit: str,
    description: str,
    prep_info: str,
    safety_notes: str,
    location: str,
    deadline_dt: datetime | None,
    contact: str,
    safety_confirmed: bool,
    db_path: Path | None = None,
) -> int:
    err = validate_donation_input(food_name, quantity, location, deadline_dt, safety_confirmed)
    if err:
        raise ServiceError(err)

    if food_type not in FOOD_CATEGORIES:
        food_type = "Other"
    if unit not in QUANTITY_UNITS:
        unit = "portions"

    dl_iso = deadline_dt.replace(second=0, microsecond=0).isoformat(timespec="seconds")  # type: ignore[union-attr]
    dl_display = deadline_dt.strftime("%d %b %Y, %I:%M %p")  # type: ignore[union-attr]
    ts = utc_or_local_now()

    with transaction(db_path) as conn:
        user = _require_active_actor(conn, actor, ("Donor", "Admin"))
        cur = conn.execute(
            """
            INSERT INTO donations (
                donor_id, food_name, food_type, quantity, unit, description,
                prep_info, safety_notes, location, pickup_by, pickup_deadline_iso,
                contact, safety_confirmed, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'AVAILABLE', ?, ?)
            """,
            (
                user["id"],
                clean_text(food_name, MAX_NAME_LEN),
                food_type,
                int(quantity),
                unit,
                clean_text(description, MAX_TEXT_LEN),
                clean_text(prep_info, 300),
                clean_text(safety_notes, 400),
                clean_text(location, MAX_LOCATION_LEN),
                dl_display,
                dl_iso,
                clean_text(contact, MAX_CONTACT_LEN),
                ts,
                ts,
            ),
        )
        donation_id = int(cur.lastrowid)
        log_delivery_event(
            conn, donation_id, "", "AVAILABLE", user["id"], user["role"], None, "Donation published"
        )
        log_activity(conn, "donation", donation_id, "CREATE", "", "AVAILABLE", user["id"], user["role"])
        return donation_id


def claim_donation(
    actor: dict[str, Any],
    donation_id: int,
    note: str = "",
    db_path: Path | None = None,
) -> None:
    """Atomically claim an AVAILABLE donation. Prevents duplicate claims across volunteers."""
    expire_overdue_donations(db_path)
    with transaction(db_path, immediate=True) as conn:
        user = _require_active_actor(conn, actor, ("Volunteer",))
        ts = utc_or_local_now()
        cur = conn.execute(
            """
            UPDATE donations
            SET status = 'CLAIMED', volunteer_id = ?, updated_at = ?
            WHERE id = ? AND status = 'AVAILABLE'
            """,
            (user["id"], ts, int(donation_id)),
        )
        if cur.rowcount == 0:
            raise ServiceError("err_cannot_claim")
        log_delivery_event(
            conn,
            int(donation_id),
            "AVAILABLE",
            "CLAIMED",
            user["id"],
            user["role"],
            user["id"],
            clean_text(note, 300) or "Volunteer claimed pickup",
        )
        log_activity(
            conn,
            "donation",
            int(donation_id),
            "CLAIM",
            "AVAILABLE",
            "CLAIMED",
            user["id"],
            user["role"],
            clean_text(note, 300),
        )


def advance_donation_status(
    actor: dict[str, Any],
    donation_id: int,
    new_status: str,
    note: str = "",
    db_path: Path | None = None,
) -> None:
    """Update a donation status strictly following allowed transitions and ownership."""
    with transaction(db_path, immediate=True) as conn:
        user = _require_active_actor(conn, actor, ("Volunteer", "Admin"))
        row = conn.execute("SELECT * FROM donations WHERE id = ?", (int(donation_id),)).fetchone()
        if not row:
            raise ServiceError("err_invalid_transition")

        old_status = row["status"]
        if user["role"] == "Volunteer":
            if row["volunteer_id"] != user["id"]:
                raise ServiceError("unauthorized")
            allowed = VOLUNTEER_DELIVERY_TRANSITIONS.get(old_status, ())
        else:
            allowed = ADMIN_DONATION_TRANSITIONS.get(old_status, ())

        if new_status not in allowed:
            raise ServiceError("err_invalid_transition")

        clean_note = clean_text(note, 300)
        ts = utc_or_local_now()
        if new_status == "CANCELLED":
            if not clean_note:
                raise ServiceError("err_reason_required")
            conn.execute(
                """
                UPDATE donations
                SET status = 'CANCELLED', cancelled_reason = ?, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (clean_note, ts, int(donation_id), old_status),
            )
        else:
            conn.execute(
                """
                UPDATE donations
                SET status = ?, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (new_status, ts, int(donation_id), old_status),
            )

        log_delivery_event(
            conn,
            int(donation_id),
            old_status,
            new_status,
            user["id"],
            user["role"],
            row["volunteer_id"],
            clean_note,
        )
        log_activity(
            conn,
            "donation",
            int(donation_id),
            "STATUS_CHANGE",
            old_status,
            new_status,
            user["id"],
            user["role"],
            clean_note,
        )


def cancel_donation(
    actor: dict[str, Any],
    donation_id: int,
    reason: str,
    db_path: Path | None = None,
) -> None:
    """Allow owning donor (while AVAILABLE/CLAIMED) or Admin to cancel with reason."""
    clean_reason = clean_text(reason, 300)
    if not clean_reason:
        raise ServiceError("err_reason_required")

    with transaction(db_path, immediate=True) as conn:
        user = _require_active_actor(conn, actor, ("Donor", "Admin"))
        row = conn.execute("SELECT * FROM donations WHERE id = ?", (int(donation_id),)).fetchone()
        if not row:
            raise ServiceError("err_invalid_transition")
        old_status = row["status"]
        if user["role"] == "Donor":
            if row["donor_id"] != user["id"]:
                raise ServiceError("unauthorized")
            if old_status not in ("AVAILABLE", "CLAIMED"):
                raise ServiceError("err_invalid_transition")
        elif old_status in ("DELIVERED", "EXPIRED", "CANCELLED"):
            raise ServiceError("err_invalid_transition")

        ts = utc_or_local_now()
        conn.execute(
            """
            UPDATE donations
            SET status = 'CANCELLED', cancelled_reason = ?, updated_at = ?
            WHERE id = ? AND status = ?
            """,
            (clean_reason, ts, int(donation_id), old_status),
        )
        log_delivery_event(
            conn,
            int(donation_id),
            old_status,
            "CANCELLED",
            user["id"],
            user["role"],
            row["volunteer_id"],
            clean_reason,
        )
        log_activity(
            conn,
            "donation",
            int(donation_id),
            "CANCEL",
            old_status,
            "CANCELLED",
            user["id"],
            user["role"],
            clean_reason,
        )


# -------------------- FAMILY REQUESTS --------------------

def create_family_request(
    actor: dict[str, Any],
    request_type: str,
    details: str,
    quantity: int,
    location: str,
    urgency: str,
    notes: str = "",
    db_path: Path | None = None,
) -> int:
    err = validate_request_input(details, quantity, location)
    if err:
        raise ServiceError(err)
    if request_type not in REQUEST_TYPES:
        request_type = "Food"
    if urgency not in URGENCY_LEVELS:
        urgency = "Medium"

    ts = utc_or_local_now()
    with transaction(db_path) as conn:
        user = _require_active_actor(conn, actor, ("Family",))
        cur = conn.execute(
            """
            INSERT INTO family_requests (
                family_id, request_type, details, quantity, location, urgency,
                notes, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
            """,
            (
                user["id"],
                request_type,
                clean_text(details, MAX_TEXT_LEN),
                int(quantity),
                clean_text(location, MAX_LOCATION_LEN),
                urgency,
                clean_text(notes, 400),
                ts,
                ts,
            ),
        )
        req_id = int(cur.lastrowid)
        log_activity(
            conn,
            "request",
            req_id,
            "CREATE",
            "",
            "PENDING",
            user["id"],
            user["role"],
            f"{request_type} request ({urgency})",
        )
        return req_id


def update_request_status(
    actor: dict[str, Any],
    request_id: int,
    new_status: str,
    note: str = "",
    linked_donation_id: int | None = None,
    verified_fulfillment: bool = False,
    db_path: Path | None = None,
) -> None:
    """Admin-only strictly ordered request lifecycle update with medical guard."""
    clean_note = clean_text(note, 400)
    with transaction(db_path, immediate=True) as conn:
        user = _require_active_actor(conn, actor, ("Admin",))
        req = conn.execute("SELECT * FROM family_requests WHERE id = ?", (int(request_id),)).fetchone()
        if not req:
            raise ServiceError("err_invalid_transition")

        old_status = req["status"]
        allowed = ADMIN_REQUEST_TRANSITIONS.get(old_status, ())
        if new_status not in allowed:
            raise ServiceError("err_invalid_transition")

        if new_status == "REJECTED" and not clean_note:
            raise ServiceError("err_reason_required")

        if new_status == "FULFILLED" and not verified_fulfillment:
            raise ServiceError("err_reason_required")

        final_link = req["linked_donation_id"]
        if linked_donation_id is not None:
            if req["request_type"] == "Medical":
                raise ServiceError("err_medical_food_link")
            don = conn.execute("SELECT id, status FROM donations WHERE id = ?", (int(linked_donation_id),)).fetchone()
            if not don or don["status"] in ("EXPIRED", "CANCELLED"):
                raise ServiceError("err_invalid_transition")
            final_link = int(don["id"])

        ts = utc_or_local_now()
        fulfilled_by = user["id"] if new_status == "FULFILLED" else req["fulfilled_by"]
        conn.execute(
            """
            UPDATE family_requests
            SET status = ?, admin_note = ?, linked_donation_id = ?,
                reviewed_by = ?, fulfilled_by = ?, updated_at = ?
            WHERE id = ? AND status = ?
            """,
            (
                new_status,
                clean_note or req["admin_note"] or "",
                final_link,
                user["id"],
                fulfilled_by,
                ts,
                int(request_id),
                old_status,
            ),
        )
        log_activity(
            conn,
            "request",
            int(request_id),
            "STATUS_CHANGE",
            old_status,
            new_status,
            user["id"],
            user["role"],
            clean_note,
        )


# -------------------- ADMIN USER MANAGEMENT --------------------

def set_user_active_status(
    actor: dict[str, Any],
    target_user_id: int,
    is_active: bool,
    reason: str = "",
    db_path: Path | None = None,
) -> None:
    clean_reason = clean_text(reason, 300)
    if not is_active and not clean_reason:
        raise ServiceError("err_reason_required")

    with transaction(db_path, immediate=True) as conn:
        admin = _require_active_actor(conn, actor, ("Admin",))
        target = conn.execute("SELECT id, role, is_active FROM users WHERE id = ?", (int(target_user_id),)).fetchone()
        if not target:
            raise ServiceError("unauthorized")

        if not is_active and int(target["id"]) == int(admin["id"]):
            raise ServiceError("err_cannot_suspend_self")

        if not is_active and target["role"] == "Admin" and target["is_active"]:
            active_admins = conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role = 'Admin' AND is_active = 1"
            ).fetchone()["n"]
            if active_admins <= 1:
                raise ServiceError("err_cannot_suspend_last_admin")

        old_state = "ACTIVE" if target["is_active"] else "SUSPENDED"
        new_state = "ACTIVE" if is_active else "SUSPENDED"
        conn.execute(
            "UPDATE users SET is_active = ?, updated_at = ? WHERE id = ?",
            (1 if is_active else 0, utc_or_local_now(), int(target_user_id)),
        )
        log_activity(
            conn,
            "user",
            int(target_user_id),
            "SUSPEND" if not is_active else "REACTIVATE",
            old_state,
            new_state,
            admin["id"],
            admin["role"],
            clean_reason,
        )


# -------------------- READ / QUERY SERVICES (PRIVACY-AWARE) --------------------

def list_donations_for_donor(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    expire_overdue_donations(db_path)
    return query_all(
        """
        SELECT d.id, d.food_name, d.food_type, d.quantity, d.unit, d.description,
               d.prep_info, d.safety_notes, d.location, d.pickup_by, d.pickup_deadline_iso,
               d.status, d.matched_request_id, d.cancelled_reason, d.created_at, d.updated_at,
               v.name AS volunteer_name
        FROM donations d
        LEFT JOIN users v ON v.id = d.volunteer_id
        WHERE d.donor_id = ?
        ORDER BY d.id DESC
        """,
        (int(actor["id"]),),
        db_path=db_path,
    )


def list_available_donations(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Public volunteer browse view: hides donor email/private phone contact."""
    expire_overdue_donations(db_path)
    return query_all(
        """
        SELECT d.id, d.food_name, d.food_type, d.quantity, d.unit, d.description,
               d.prep_info, d.safety_notes, d.location, d.pickup_by, d.pickup_deadline_iso,
               d.status, d.created_at, u.name AS donor_name
        FROM donations d
        JOIN users u ON u.id = d.donor_id
        WHERE d.status = 'AVAILABLE'
        ORDER BY d.pickup_deadline_iso ASC, d.id DESC
        """,
        db_path=db_path,
    )


def list_volunteer_donations(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    """Assigned donations for this volunteer (includes pickup contact for active deliveries)."""
    return query_all(
        """
        SELECT d.id, d.food_name, d.food_type, d.quantity, d.unit, d.description,
               d.prep_info, d.safety_notes, d.location, d.pickup_by, d.pickup_deadline_iso,
               d.contact, d.status, d.matched_request_id, d.created_at, d.updated_at,
               u.name AS donor_name
        FROM donations d
        JOIN users u ON u.id = d.donor_id
        WHERE d.volunteer_id = ?
        ORDER BY d.id DESC
        """,
        (int(actor["id"]),),
        db_path=db_path,
    )


def list_requests_for_family(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    """Strictly scoped to the signed-in family account."""
    return query_all(
        """
        SELECT id, request_type, details, quantity, location, urgency, notes,
               status, linked_donation_id, admin_note, created_at, updated_at
        FROM family_requests
        WHERE family_id = ?
        ORDER BY id DESC
        """,
        (int(actor["id"]),),
        db_path=db_path,
    )


def list_all_donations_admin(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    expire_overdue_donations(db_path)
    return query_all(
        """
        SELECT d.id, d.food_name, d.food_type, d.quantity, d.unit, d.description,
               d.prep_info, d.safety_notes, d.location, d.pickup_by, d.pickup_deadline_iso,
               d.contact, d.status, d.volunteer_id, d.matched_request_id, d.cancelled_reason,
               d.created_at, d.updated_at,
               u.name AS donor_name, v.name AS volunteer_name
        FROM donations d
        JOIN users u ON u.id = d.donor_id
        LEFT JOIN users v ON v.id = d.volunteer_id
        ORDER BY d.id DESC
        """,
        db_path=db_path,
    )


def list_all_requests_admin(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    return query_all(
        """
        SELECT r.id, r.family_id, r.request_type, r.details, r.quantity, r.location,
               r.urgency, r.notes, r.status, r.linked_donation_id, r.admin_note,
               r.created_at, r.updated_at, u.name AS family_name
        FROM family_requests r
        JOIN users u ON u.id = r.family_id
        ORDER BY
            CASE r.urgency WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END,
            r.id DESC
        """,
        db_path=db_path,
    )


def list_all_users_admin(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    """Never selects password_hash or salt."""
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    return query_all(
        """
        SELECT id, name, email, role, phone, area, is_active, created_at, updated_at
        FROM users
        ORDER BY id DESC
        """,
        db_path=db_path,
    )


def list_delivery_events_for_donor(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    return query_all(
        """
        SELECT e.id, e.donation_id, d.food_name, e.old_status, e.new_status,
               e.actor_role, e.note, e.created_at
        FROM delivery_events e
        JOIN donations d ON d.id = e.donation_id
        WHERE d.donor_id = ?
        ORDER BY e.id DESC
        LIMIT 100
        """,
        (int(actor["id"]),),
        db_path=db_path,
    )


def list_activity_for_family(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    return query_all(
        """
        SELECT a.id, a.entity_id AS request_id, a.action, a.old_status, a.new_status,
               a.actor_role, a.reason, a.created_at
        FROM activity_logs a
        JOIN family_requests r ON r.id = a.entity_id
        WHERE a.entity_type = 'request' AND r.family_id = ?
        ORDER BY a.id DESC
        LIMIT 100
        """,
        (int(actor["id"]),),
        db_path=db_path,
    )


def list_delivery_events_admin(actor: dict[str, Any], limit: int = 200, db_path: Path | None = None) -> list[dict[str, Any]]:
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    return query_all(
        """
        SELECT e.id, e.donation_id, d.food_name, e.old_status, e.new_status,
               u.name AS actor_name, e.actor_role, e.note, e.created_at
        FROM delivery_events e
        JOIN donations d ON d.id = e.donation_id
        LEFT JOIN users u ON u.id = e.actor_id
        ORDER BY e.id DESC
        LIMIT ?
        """,
        (int(limit),),
        db_path=db_path,
    )


def list_activity_logs_admin(
    actor: dict[str, Any],
    limit: int = 200,
    target_user_id: int | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    if target_user_id is not None:
        return query_all(
            """
            SELECT a.id, a.entity_type, a.entity_id, a.action, a.old_status, a.new_status,
                   u.name AS actor_name, a.actor_role, a.reason, a.created_at
            FROM activity_logs a
            LEFT JOIN users u ON u.id = a.actor_id
            WHERE a.actor_id = ? OR (a.entity_type = 'user' AND a.entity_id = ?)
            ORDER BY a.id DESC
            LIMIT ?
            """,
            (int(target_user_id), int(target_user_id), int(limit)),
            db_path=db_path,
        )
    return query_all(
        """
        SELECT a.id, a.entity_type, a.entity_id, a.action, a.old_status, a.new_status,
               u.name AS actor_name, a.actor_role, a.reason, a.created_at
        FROM activity_logs a
        LEFT JOIN users u ON u.id = a.actor_id
        ORDER BY a.id DESC
        LIMIT ?
        """,
        (int(limit),),
        db_path=db_path,
    )


def get_admin_stats(actor: dict[str, Any], db_path: Path | None = None) -> dict[str, int]:
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    expire_overdue_donations(db_path)
    return {
        "total_users": (query_one("SELECT COUNT(*) n FROM users", db_path=db_path) or {"n": 0})["n"],
        "donors": (query_one("SELECT COUNT(*) n FROM users WHERE role='Donor'", db_path=db_path) or {"n": 0})["n"],
        "volunteers": (query_one("SELECT COUNT(*) n FROM users WHERE role='Volunteer'", db_path=db_path) or {"n": 0})["n"],
        "families": (query_one("SELECT COUNT(*) n FROM users WHERE role='Family'", db_path=db_path) or {"n": 0})["n"],
        "total_donations": (query_one("SELECT COUNT(*) n FROM donations", db_path=db_path) or {"n": 0})["n"],
        "available_donations": (query_one("SELECT COUNT(*) n FROM donations WHERE status='AVAILABLE'", db_path=db_path) or {"n": 0})["n"],
        "claimed_donations": (query_one("SELECT COUNT(*) n FROM donations WHERE status IN ('CLAIMED','PICKED_UP','OUT_FOR_DELIVERY')", db_path=db_path) or {"n": 0})["n"],
        "delivered_donations": (query_one("SELECT COUNT(*) n FROM donations WHERE status='DELIVERED'", db_path=db_path) or {"n": 0})["n"],
        "expired_donations": (query_one("SELECT COUNT(*) n FROM donations WHERE status='EXPIRED'", db_path=db_path) or {"n": 0})["n"],
        "cancelled_donations": (query_one("SELECT COUNT(*) n FROM donations WHERE status='CANCELLED'", db_path=db_path) or {"n": 0})["n"],
        "total_requests": (query_one("SELECT COUNT(*) n FROM family_requests", db_path=db_path) or {"n": 0})["n"],
        "pending_requests": (query_one("SELECT COUNT(*) n FROM family_requests WHERE status IN ('PENDING','UNDER_REVIEW')", db_path=db_path) or {"n": 0})["n"],
        "approved_requests": (query_one("SELECT COUNT(*) n FROM family_requests WHERE status='APPROVED'", db_path=db_path) or {"n": 0})["n"],
        "fulfilled_requests": (query_one("SELECT COUNT(*) n FROM family_requests WHERE status='FULFILLED'", db_path=db_path) or {"n": 0})["n"],
    }


# -------------------- FICTIONAL DEMO SEEDER --------------------

def seed_demo_data(db_path: Path | None = None) -> dict[str, int]:
    """Idempotently populate fictional sample data for a hackathon walkthrough."""
    created = {"users": 0, "donations": 0, "requests": 0}
    now_dt = datetime.now()
    ts = now_dt.isoformat(timespec="seconds")

    demo_users = [
        ("Al-Noor Caterers", "donor1@khidmat.demo", "Demo@1234", "Donor", "0300-0000101", "Saddar, Karachi"),
        ("Bakers Guild", "donor2@khidmat.demo", "Demo@1234", "Donor", "0300-0000102", "Clifton, Karachi"),
        ("Bilal Ahmed", "volunteer1@khidmat.demo", "Demo@1234", "Volunteer", "0300-0000201", "Saddar, Karachi"),
        ("Sana Tariq", "volunteer2@khidmat.demo", "Demo@1234", "Volunteer", "0300-0000202", "Gulshan-e-Iqbal, Karachi"),
        ("Tariq Household", "family1@khidmat.demo", "Demo@1234", "Family", "", "Saddar, Karachi"),
        ("Fatima Household", "family2@khidmat.demo", "Demo@1234", "Family", "", "Gulshan-e-Iqbal, Karachi"),
        ("Hassan Household", "family3@khidmat.demo", "Demo@1234", "Family", "", "Clifton, Karachi"),
    ]

    with transaction(db_path) as conn:
        uid_map: dict[str, int] = {}
        for name, email, pwd, role, phone, area in demo_users:
            row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if row:
                uid_map[email] = int(row["id"])
            else:
                ph, salt = hash_password(pwd)
                cur = conn.execute(
                    """
                    INSERT INTO users (name, email, password_hash, salt, role, phone, area, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (name, email, ph, salt, role, phone, area, ts, ts),
                )
                uid_map[email] = int(cur.lastrowid)
                created["users"] += 1

        # Only add sample donations/requests if none exist yet
        if conn.execute("SELECT COUNT(*) n FROM donations").fetchone()["n"] == 0:
            samples_d = [
                (
                    uid_map["donor1@khidmat.demo"],
                    "Chicken Biryani Meal Boxes",
                    "Non-Vegetarian",
                    30,
                    "meals",
                    "Freshly cooked event surplus packed in individual sealed boxes.",
                    "Cooked 2 hours ago; consume within 6 hours",
                    "Kept warm in insulated thermal crates",
                    "Saddar, Karachi",
                    now_dt + timedelta(hours=5),
                    "0300-0000101",
                    "AVAILABLE",
                    None,
                ),
                (
                    uid_map["donor2@khidmat.demo"],
                    "Whole Wheat Bread & Buns",
                    "Bakery",
                    20,
                    "packages",
                    "Same-day bakery assortment in clean paper bags.",
                    "Baked this morning; best before tomorrow evening",
                    "Stored in dry, cool shelving",
                    "Clifton, Karachi",
                    now_dt + timedelta(hours=18),
                    "0300-0000102",
                    "AVAILABLE",
                    None,
                ),
                (
                    uid_map["donor1@khidmat.demo"],
                    "Daal Chawal Vegetarian Trays",
                    "Vegetarian",
                    25,
                    "portions",
                    "Nutritious lentil and rice trays with utensils included.",
                    "Prepared today; best within 5 hours",
                    "Sealed aluminum trays",
                    "Gulshan-e-Iqbal, Karachi",
                    now_dt + timedelta(hours=4),
                    "0300-0000101",
                    "CLAIMED",
                    uid_map["volunteer2@khidmat.demo"],
                ),
                (
                    uid_map["donor2@khidmat.demo"],
                    "Dry Ration Essentials Pack",
                    "Packaged",
                    12,
                    "packages",
                    "Flour, lentils, cooking oil, and rice sealed retail packs.",
                    "Factory sealed; expiry 2027-06",
                    "Room temperature dry storage",
                    "Saddar, Karachi",
                    now_dt - timedelta(days=1),
                    "0300-0000102",
                    "DELIVERED",
                    uid_map["volunteer1@khidmat.demo"],
                ),
                (
                    uid_map["donor1@khidmat.demo"],
                    "Morning Sandwich Boxes",
                    "Vegetarian",
                    10,
                    "meals",
                    "Leftover breakfast sandwiches (deadline elapsed).",
                    "Prepared yesterday morning",
                    "Ambient temperature",
                    "Saddar, Karachi",
                    now_dt - timedelta(hours=4),
                    "0300-0000101",
                    "EXPIRED",
                    None,
                ),
            ]
            for d in samples_d:
                donor_id, fname, ftype, qty, unit, desc, prep, safety, loc, dl, contact, status, vol_id = d
                cur = conn.execute(
                    """
                    INSERT INTO donations (
                        donor_id, food_name, food_type, quantity, unit, description,
                        prep_info, safety_notes, location, pickup_by, pickup_deadline_iso,
                        contact, safety_confirmed, status, volunteer_id, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                    """,
                    (
                        donor_id,
                        fname,
                        ftype,
                        qty,
                        unit,
                        desc,
                        prep,
                        safety,
                        loc,
                        dl.strftime("%d %b %Y, %I:%M %p"),
                        dl.replace(second=0, microsecond=0).isoformat(timespec="seconds"),
                        contact,
                        status,
                        vol_id,
                        ts,
                        ts,
                    ),
                )
                did = int(cur.lastrowid)
                log_delivery_event(conn, did, "", "AVAILABLE", donor_id, "Donor", None, "Sample donation created")
                if status != "AVAILABLE":
                    log_delivery_event(
                        conn,
                        did,
                        "AVAILABLE",
                        status,
                        vol_id,
                        "Volunteer" if vol_id else "System",
                        vol_id,
                        "Sample demo transition",
                    )
                created["donations"] += 1

        if conn.execute("SELECT COUNT(*) n FROM family_requests").fetchone()["n"] == 0:
            samples_r = [
                (
                    uid_map["family1@khidmat.demo"],
                    "Food",
                    "Need cooked dinner meals for 6 family members including elders.",
                    6,
                    "Saddar, Karachi",
                    "High",
                    "Prefer evening drop-off before 8 PM",
                    "APPROVED",
                ),
                (
                    uid_map["family2@khidmat.demo"],
                    "Food",
                    "Weekly staple food or vegetarian meal portions for 8 people.",
                    8,
                    "Gulshan-e-Iqbal, Karachi",
                    "Medium",
                    "Vegetarian meals preferred if possible",
                    "UNDER_REVIEW",
                ),
                (
                    uid_map["family3@khidmat.demo"],
                    "Food",
                    "Bakery items or packaged breakfast staples for children.",
                    10,
                    "Clifton, Karachi",
                    "Medium",
                    "",
                    "PENDING",
                ),
                (
                    uid_map["family1@khidmat.demo"],
                    "Medical",
                    "General clinic visit voucher support (no sensitive medical details shared).",
                    1,
                    "Saddar, Karachi",
                    "High",
                    "Requesting admin review for community clinic referral",
                    "UNDER_REVIEW",
                ),
            ]
            for fam_id, rtype, details, qty, loc, urg, notes, status in samples_r:
                cur = conn.execute(
                    """
                    INSERT INTO family_requests (
                        family_id, request_type, details, quantity, location, urgency,
                        notes, status, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (fam_id, rtype, details, qty, loc, urg, notes, status, ts, ts),
                )
                rid = int(cur.lastrowid)
                log_activity(conn, "request", rid, "CREATE", "", status, fam_id, "Family", "Sample demo request")
                created["requests"] += 1

    return created
