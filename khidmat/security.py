"""Password hashing, input validation, and privacy/sanitization helpers."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime
from typing import Any

from khidmat.config import (
    MAX_CONTACT_LEN,
    MAX_DONATION_QTY,
    MAX_EMAIL_LEN,
    MAX_LOCATION_LEN,
    MAX_NAME_LEN,
    MAX_REQUEST_QTY,
    MAX_TEXT_LEN,
    MIN_PASSWORD_LEN,
    PUBLIC_ROLES,
)

PBKDF2_ITERATIONS = 600_000
LEGACY_PBKDF2_ITERATIONS = 180_000
_HASH_PREFIX = f"pbkdf2_sha256${PBKDF2_ITERATIONS}$"

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Return (encoded_hash, salt) using PBKDF2-HMAC-SHA256 (600k iterations)."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"{_HASH_PREFIX}{digest}", salt


def verify_password(password: str, salt: str, stored_hash: str) -> tuple[bool, bool]:
    """Verify a password against current or legacy PBKDF2 hashes.

    Returns (is_valid, needs_rehash).
    """
    if not password or not salt or not stored_hash:
        return False, False

    if stored_hash.startswith("pbkdf2_sha256$"):
        parts = stored_hash.split("$", 2)
        if len(parts) != 3:
            return False, False
        try:
            iters = int(parts[1])
        except ValueError:
            return False, False
        expected = parts[2]
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iters,
        ).hex()
        ok = hmac.compare_digest(digest, expected)
        return ok, (ok and iters < PBKDF2_ITERATIONS)

    # Legacy MVP format: bare hex digest with 180,000 iterations
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        LEGACY_PBKDF2_ITERATIONS,
    ).hex()
    ok = hmac.compare_digest(digest, stored_hash)
    return ok, ok


def sanitize_user(row: Any) -> dict[str, Any]:
    """Strip sensitive credential fields before storing in session or returning to UI."""
    d = dict(row)
    d.pop("password_hash", None)
    d.pop("salt", None)
    return d


def clean_text(value: str | None, max_len: int = MAX_TEXT_LEN) -> str:
    """Trim whitespace and strip control chars (preserving newlines)."""
    if not value:
        return ""
    cleaned = "".join(ch for ch in str(value) if ch in ("\n", "\t") or ord(ch) >= 32)
    return cleaned.strip()[:max_len]


def is_valid_email(email: str) -> bool:
    email = (email or "").strip()
    return 3 <= len(email) <= MAX_EMAIL_LEN and bool(EMAIL_RE.match(email))


def validate_registration(
    name: str,
    email: str,
    password: str,
    confirm_password: str,
    role: str,
    accepted_terms: bool,
) -> str | None:
    """Return an i18n error key if invalid, otherwise None."""
    name_clean = clean_text(name, MAX_NAME_LEN)
    if len(name_clean) < 2:
        return "err_name_required"
    if not is_valid_email(email):
        return "err_email_invalid"
    if len(password or "") < MIN_PASSWORD_LEN:
        return "err_password_short"
    if not (any(c.isalpha() for c in password) and any(c.isdigit() for c in password)):
        return "err_password_weak"
    if password != confirm_password:
        return "err_password_mismatch"
    if role not in PUBLIC_ROLES:
        return "err_role_invalid"
    if not accepted_terms:
        return "err_terms_required"
    return None


def validate_donation_input(
    food_name: str,
    quantity: int | float,
    location: str,
    deadline_dt: datetime | None,
    safety_confirmed: bool,
    now_dt: datetime | None = None,
) -> str | None:
    """Return an i18n error key if invalid, otherwise None."""
    if not clean_text(food_name, MAX_NAME_LEN) or not clean_text(location, MAX_LOCATION_LEN):
        return "err_food_required"
    try:
        qty = int(quantity)
    except (TypeError, ValueError):
        return "err_qty_positive"
    if qty <= 0 or qty > MAX_DONATION_QTY:
        return "err_qty_positive"
    if deadline_dt is None:
        return "err_deadline_invalid"
    ref = now_dt or datetime.now()
    if deadline_dt <= ref:
        return "err_deadline_invalid"
    if not safety_confirmed:
        return "err_safety_confirm"
    return None


def validate_request_input(
    details: str,
    quantity: int | float,
    location: str,
) -> str | None:
    """Return an i18n error key if invalid, otherwise None."""
    if not clean_text(details, MAX_TEXT_LEN) or not clean_text(location, MAX_LOCATION_LEN):
        return "err_request_required"
    try:
        qty = int(quantity)
    except (TypeError, ValueError):
        return "err_qty_positive"
    if qty <= 0 or qty > MAX_REQUEST_QTY:
        return "err_qty_positive"
    return None


def mask_contact(contact: str | None) -> str:
    """Partially mask a phone/contact string for privacy in non-privileged views."""
    raw = clean_text(contact, MAX_CONTACT_LEN)
    if not raw:
        return ""
    if len(raw) <= 4:
        return "****"
    return "•" * (len(raw) - 4) + raw[-4:]
