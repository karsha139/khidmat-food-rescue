"""Central configuration, domain constants, and lifecycle state machines."""

from __future__ import annotations

import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = APP_ROOT / "khidmat.db"


def get_db_path() -> Path:
    """Resolve the active SQLite database path from environment or default."""
    override = os.getenv("KHIDMAT_DB_PATH", "").strip()
    return Path(override) if override else DEFAULT_DB_PATH


# Brand palette (also mirrored in .streamlit/config.toml)
PALETTE = {
    "primary": "#123B32",
    "secondary": "#16845B",
    "dark": "#102A24",
    "gold": "#B89552",
    "background": "#F5F8F6",
    "surface": "#FFFFFF",
    "border": "#E1EAE4",
    "muted": "#51665F",
    "danger": "#B42318",
    "info": "#1E5F74",
}

# Roles
ROLES = ("Donor", "Volunteer", "Family", "Admin")
PUBLIC_ROLES = ("Donor", "Volunteer", "Family")

# Food donation attributes
FOOD_CATEGORIES = ("Vegetarian", "Non-Vegetarian", "Bakery", "Packaged", "Other")
QUANTITY_UNITS = ("meals", "portions", "kg", "packages")

# Family request attributes
REQUEST_TYPES = ("Food", "Medical")
URGENCY_LEVELS = ("High", "Medium", "Low")

# Donation lifecycle
DONATION_STATUSES = (
    "AVAILABLE",
    "CLAIMED",
    "PICKED_UP",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "EXPIRED",
    "CANCELLED",
)

VOLUNTEER_DELIVERY_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "CLAIMED": ("PICKED_UP",),
    "PICKED_UP": ("OUT_FOR_DELIVERY",),
    "OUT_FOR_DELIVERY": ("DELIVERED",),
}

ADMIN_DONATION_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "AVAILABLE": ("CANCELLED", "EXPIRED"),
    "CLAIMED": ("PICKED_UP", "CANCELLED"),
    "PICKED_UP": ("OUT_FOR_DELIVERY", "CANCELLED"),
    "OUT_FOR_DELIVERY": ("DELIVERED", "CANCELLED"),
    "DELIVERED": (),
    "EXPIRED": (),
    "CANCELLED": (),
}

# Family request lifecycle (strictly ordered; admin verified)
REQUEST_STATUSES = (
    "PENDING",
    "UNDER_REVIEW",
    "APPROVED",
    "FULFILLED",
    "REJECTED",
)

ADMIN_REQUEST_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "PENDING": ("UNDER_REVIEW", "REJECTED"),
    "UNDER_REVIEW": ("APPROVED", "REJECTED"),
    "APPROVED": ("FULFILLED", "REJECTED"),
    "FULFILLED": (),
    "REJECTED": (),
}

# Match review statuses
MATCH_REVIEW_STATUSES = ("SUGGESTED", "ACCEPTED", "REJECTED")

# Status badge colors (color names supported by st.badge)
STATUS_BADGE_COLORS: dict[str, str] = {
    "AVAILABLE": "green",
    "CLAIMED": "blue",
    "PICKED_UP": "blue",
    "OUT_FOR_DELIVERY": "orange",
    "DELIVERED": "green",
    "EXPIRED": "gray",
    "CANCELLED": "red",
    "PENDING": "orange",
    "UNDER_REVIEW": "blue",
    "APPROVED": "green",
    "FULFILLED": "green",
    "REJECTED": "red",
    "SUGGESTED": "orange",
    "ACCEPTED": "green",
    "High": "red",
    "Medium": "orange",
    "Low": "gray",
}

STATUS_ICONS: dict[str, str] = {
    "AVAILABLE": ":material/inventory_2:",
    "CLAIMED": ":material/assignment_ind:",
    "PICKED_UP": ":material/local_shipping:",
    "OUT_FOR_DELIVERY": ":material/route:",
    "DELIVERED": ":material/check_circle:",
    "EXPIRED": ":material/timer_off:",
    "CANCELLED": ":material/cancel:",
    "PENDING": ":material/hourglass_top:",
    "UNDER_REVIEW": ":material/manage_search:",
    "APPROVED": ":material/verified:",
    "FULFILLED": ":material/task_alt:",
    "REJECTED": ":material/block:",
    "SUGGESTED": ":material/auto_awesome:",
    "ACCEPTED": ":material/thumb_up:",
}

# Demo admin defaults (can be overridden by environment variables)
DEFAULT_ADMIN_NAME = os.getenv("KHIDMAT_ADMIN_NAME", "Khidmat Admin").strip() or "Khidmat Admin"
DEFAULT_ADMIN_EMAIL = (os.getenv("KHIDMAT_ADMIN_EMAIL", "admin@khidmat.local").strip() or "admin@khidmat.local").lower()
DEFAULT_ADMIN_PASSWORD = os.getenv("KHIDMAT_ADMIN_PASSWORD", "Admin@123")

# Gemini configuration
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"
GEMINI_TIMEOUT_SECONDS = 18

# Validation limits
MAX_NAME_LEN = 100
MAX_EMAIL_LEN = 160
MAX_TEXT_LEN = 1200
MAX_LOCATION_LEN = 180
MAX_CONTACT_LEN = 60
MAX_DONATION_QTY = 10000
MAX_REQUEST_QTY = 5000
MIN_PASSWORD_LEN = 8
