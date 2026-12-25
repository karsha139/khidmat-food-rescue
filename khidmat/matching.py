"""Hybrid AI matching engine (deterministic Python rules + optional Gemini)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from khidmat.config import GEMINI_DEFAULT_MODEL, GEMINI_TIMEOUT_SECONDS
from khidmat.db import log_activity, query_all, query_one, transaction, utc_or_local_now
from khidmat.services import ServiceError, _parse_deadline, _require_active_actor, expire_overdue_donations


def is_gemini_configured() -> bool:
    """Return True when GEMINI_API_KEY is present in the environment."""
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def _normalize_area(text: str) -> str:
    return " ".join((text or "").lower().replace(",", " ").split())


def _areas_match(a: str, b: str) -> tuple[bool, bool]:
    """Return (exact_match, partial_token_match)."""
    na, nb = _normalize_area(a), _normalize_area(b)
    if not na or not nb:
        return False, False
    if na == nb:
        return True, True
    if na in nb or nb in na:
        return True, True
    ta, tb = set(na.split()), set(nb.split())
    # Ignore very short generic tokens
    overlap = {tok for tok in (ta & tb) if len(tok) >= 4}
    return False, bool(overlap)


def _category_hint_matches(food_type: str, details: str, notes: str) -> tuple[bool, bool]:
    """Check if request text prefers vegetarian/bakery/packaged food."""
    text = f"{details} {notes}".lower()
    if "vegetarian" in text or "veg " in text or "meat-free" in text or "daal" in text:
        return (food_type in ("Vegetarian", "Bakery", "Packaged"), True)
    if "bakery" in text or "bread" in text or "breakfast" in text:
        return (food_type in ("Bakery", "Packaged"), True)
    if "ration" in text or "packaged" in text or "dry" in text:
        return (food_type == "Packaged", True)
    return (False, False)


def _is_donation_eligible(donation: dict[str, Any] | None, now_dt: datetime | None = None) -> bool:
    if not donation:
        return False
    if donation.get("status") != "AVAILABLE":
        return False
    if int(donation.get("quantity") or 0) <= 0:
        return False
    dl = _parse_deadline(donation.get("pickup_deadline_iso") or donation.get("pickup_by"))
    ref = now_dt or datetime.now()
    if dl is not None and dl <= ref:
        return False
    return True


def rule_based_match(
    donation: dict[str, Any],
    candidate_requests: list[dict[str, Any]],
    now_dt: datetime | None = None,
) -> list[dict[str, Any]]:
    """Pure, deterministic food donation matcher.

    Guarantees:
    - Returns [] if donation is expired, cancelled, unavailable, or qty <= 0.
    - Strictly excludes Medical requests.
    - Strictly excludes FULFILLED / REJECTED requests.
    - Never recommends a quantity higher than what is available.
    - Provides clear, human-readable explanations.
    """
    if not _is_donation_eligible(donation, now_dt=now_dt):
        return []

    avail_qty = int(donation["quantity"])
    d_type = str(donation.get("food_type") or "Other")
    d_loc = str(donation.get("location") or "")
    d_safety = str(donation.get("safety_notes") or "").strip()
    dl = _parse_deadline(donation.get("pickup_deadline_iso") or donation.get("pickup_by"))
    ref = now_dt or datetime.now()
    hours_left = ((dl - ref).total_seconds() / 3600.0) if dl else None

    ranked: list[dict[str, Any]] = []
    for req in candidate_requests:
        # Strict safety exclusions
        if req.get("request_type") != "Food":
            continue
        if req.get("status") not in ("PENDING", "UNDER_REVIEW", "APPROVED"):
            continue

        req_qty = int(req.get("quantity") or 0)
        if req_qty <= 0:
            continue

        score = 0
        reasons: list[str] = []

        # 1. Urgency (0..30)
        urgency = req.get("urgency", "Low")
        if urgency == "High":
            score += 30
            reasons.append("High-priority food request")
        elif urgency == "Medium":
            score += 18
            reasons.append("Medium-priority food request")
        else:
            score += 8
            reasons.append("Low-priority food request")

        # 2. Quantity fit (0..25) — never claim more than available
        if req_qty <= avail_qty:
            score += 25
            recommended_qty = req_qty
            reasons.append(f"Enough {donation.get('unit', 'units')} available ({avail_qty} vs {req_qty} needed)")
        else:
            # Partial coverage is still transparently noted & capped
            ratio = avail_qty / req_qty
            score += max(4, int(12 * ratio))
            recommended_qty = avail_qty
            reasons.append(f"Partial support only (capped at {avail_qty} available of {req_qty} requested)")

        # 3. Area / location alignment (0..25)
        exact_area, partial_area = _areas_match(d_loc, str(req.get("location") or ""))
        if exact_area:
            score += 25
            reasons.append("Same stated area")
        elif partial_area:
            score += 14
            reasons.append("Nearby / overlapping area")
        else:
            score += 2
            reasons.append("Different area — pickup logistics needed")

        # 4. Review readiness (0..10)
        if req.get("status") == "APPROVED":
            score += 10
            reasons.append("Request already approved")
        elif req.get("status") == "UNDER_REVIEW":
            score += 6
            reasons.append("Request under admin review")
        else:
            score += 3

        # 5. Food category preference & freshness/safety bonus (0..10)
        cat_ok, cat_mentioned = _category_hint_matches(
            d_type, str(req.get("details") or ""), str(req.get("notes") or "")
        )
        if cat_mentioned and cat_ok:
            score += 6
            reasons.append(f"Category ({d_type}) fits stated preference")
        elif cat_mentioned and not cat_ok:
            score -= 6
            reasons.append(f"Note: category ({d_type}) may differ from stated preference")

        if d_safety:
            score += 4
            reasons.append("Donor included storage/safety notes")
        if hours_left is not None and 0 < hours_left <= 6 and urgency == "High":
            score += 4
            reasons.append("Urgent pickup window aligns with high-priority need")

        final_score = max(0, min(100, score))
        ranked.append(
            {
                "request_id": int(req["id"]),
                "family_name": req.get("family_name", f"Family #{req.get('family_id', '')}"),
                "location": req.get("location", ""),
                "urgency": urgency,
                "status": req.get("status", ""),
                "requested_quantity": req_qty,
                "recommended_quantity": recommended_qty,
                "score": final_score,
                "engine": "Python rule engine",
                "reason": ". ".join(reasons) + ".",
            }
        )

    ranked.sort(key=lambda item: (-item["score"], item["request_id"]))
    return ranked


def _validate_gemini_payload(raw_text: str, allowed_ids: set[int]) -> dict[str, Any] | None:
    """Strictly validate Gemini JSON output and verify candidate IDs."""
    if not raw_text or not isinstance(raw_text, str):
        return None
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None

    req_id = parsed.get("request_id")
    reason = parsed.get("reason", "")
    if req_id is None:
        return None
    if isinstance(req_id, bool) or not isinstance(req_id, int):
        return None
    if req_id not in allowed_ids:
        return None
    if not isinstance(reason, str) or not reason.strip():
        return None

    return {"request_id": req_id, "reason": reason.strip()[:500]}


def call_gemini_reranker(
    donation: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Optionally ask Gemini to pick & explain the best match from pre-filtered candidates.

    Privacy: sends ZERO family names, emails, phones, or contact fields.
    Safety: validates JSON and verifies candidate ID; returns None on any error.
    """
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not candidates:
        return None

    model = os.getenv("GEMINI_MODEL", GEMINI_DEFAULT_MODEL).strip() or GEMINI_DEFAULT_MODEL
    safe_donation = {
        "food_type": donation.get("food_type"),
        "quantity": donation.get("quantity"),
        "unit": donation.get("unit"),
        "location": donation.get("location"),
        "pickup_by": donation.get("pickup_by"),
        "safety_notes_present": bool(str(donation.get("safety_notes") or "").strip()),
    }
    safe_candidates = [
        {
            "request_id": c["request_id"],
            "urgency": c["urgency"],
            "location": c["location"],
            "requested_quantity": c["requested_quantity"],
            "status": c["status"],
            "rule_score": c["score"],
        }
        for c in candidates[:10]
    ]
    prompt = (
        "You are a cautious food donation matching assistant for Khidmat. "
        "Pick the single best candidate request_id from the provided list ONLY. "
        "Never invent facts, IDs, or food safety guarantees. "
        "Respond with strict JSON only: "
        '{"request_id": <int or null>, "reason": "<one concise plain sentence>"}. '
        f"Donation: {json.dumps(safe_donation)} "
        f"Candidates: {json.dumps(safe_candidates)}"
    )
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=GEMINI_TIMEOUT_SECONDS) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError, OSError):
        return None

    allowed_ids = {c["request_id"] for c in candidates}
    return _validate_gemini_payload(text, allowed_ids)


def generate_matches_for_donation(
    actor: dict[str, Any],
    donation_id: int,
    use_gemini: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Run hybrid matching for one AVAILABLE donation and persist top recommendation."""
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")

    expire_overdue_donations(db_path)
    donation = query_one("SELECT * FROM donations WHERE id = ?", (int(donation_id),), db_path=db_path)
    if not _is_donation_eligible(donation):
        return {"donation": donation, "candidates": [], "top_match": None, "engine": "Python rule engine", "fallback_used": False}

    eligible_requests = query_all(
        """
        SELECT r.*, u.name AS family_name
        FROM family_requests r
        JOIN users u ON u.id = r.family_id
        WHERE r.request_type = 'Food'
          AND r.status IN ('PENDING', 'UNDER_REVIEW', 'APPROVED')
        ORDER BY CASE r.urgency WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END, r.id
        """,
        db_path=db_path,
    )

    candidates = rule_based_match(donation, eligible_requests)  # type: ignore[arg-type]
    if not candidates:
        return {"donation": donation, "candidates": [], "top_match": None, "engine": "Python rule engine", "fallback_used": False}

    chosen = dict(candidates[0])
    engine_used = "Python rule engine"
    fallback_used = False

    if use_gemini and is_gemini_configured():
        ai_pick = call_gemini_reranker(donation, candidates)  # type: ignore[arg-type]
        if ai_pick:
            matched_cand = next((c for c in candidates if c["request_id"] == ai_pick["request_id"]), None)
            if matched_cand:
                chosen = dict(matched_cand)
                chosen["reason"] = ai_pick["reason"]
                engine_used = "Gemini AI (validated)"
                chosen["engine"] = engine_used
        else:
            fallback_used = True
            engine_used = "Python fallback"
            chosen["engine"] = engine_used

    ts = utc_or_local_now()
    with transaction(db_path) as conn:
        admin = _require_active_actor(conn, actor, ("Admin",))
        existing = conn.execute(
            "SELECT id, review_status FROM matches WHERE donation_id = ? AND request_id = ?",
            (int(donation_id), int(chosen["request_id"])),
        ).fetchone()
        if existing:
            match_id = int(existing["id"])
            if existing["review_status"] == "SUGGESTED":
                conn.execute(
                    """
                    UPDATE matches
                    SET score = ?, explanation = ?, engine = ?, created_at = ?
                    WHERE id = ?
                    """,
                    (int(chosen["score"]), chosen["reason"], engine_used, ts, match_id),
                )
        else:
            cur = conn.execute(
                """
                INSERT INTO matches (donation_id, request_id, score, explanation, engine, review_status, created_at)
                VALUES (?, ?, ?, ?, ?, 'SUGGESTED', ?)
                """,
                (int(donation_id), int(chosen["request_id"]), int(chosen["score"]), chosen["reason"], engine_used, ts),
            )
            match_id = int(cur.lastrowid)

        log_activity(
            conn,
            "match",
            match_id,
            "SUGGEST",
            "",
            "SUGGESTED",
            admin["id"],
            admin["role"],
            f"{engine_used}: donation #{donation_id} -> request #{chosen['request_id']} ({chosen['score']}%)",
        )
        chosen["match_id"] = match_id

    return {
        "donation": donation,
        "candidates": candidates,
        "top_match": chosen,
        "engine": engine_used,
        "fallback_used": fallback_used,
    }


def review_match(
    actor: dict[str, Any],
    match_id: int,
    decision: str,
    note: str = "",
    db_path: Path | None = None,
) -> None:
    """Admin accepts or rejects a suggested match. Accepting links records without fulfilling."""
    if decision not in ("ACCEPTED", "REJECTED"):
        raise ServiceError("err_invalid_transition")

    with transaction(db_path, immediate=True) as conn:
        admin = _require_active_actor(conn, actor, ("Admin",))
        match = conn.execute("SELECT * FROM matches WHERE id = ?", (int(match_id),)).fetchone()
        if not match:
            raise ServiceError("err_invalid_transition")
        old_status = match["review_status"]
        ts = utc_or_local_now()

        if decision == "ACCEPTED":
            don = conn.execute("SELECT * FROM donations WHERE id = ?", (match["donation_id"],)).fetchone()
            req = conn.execute("SELECT * FROM family_requests WHERE id = ?", (match["request_id"],)).fetchone()
            if not req or req["request_type"] != "Food":
                raise ServiceError("err_medical_food_link")
            if not don or don["status"] in ("EXPIRED", "CANCELLED"):
                raise ServiceError("err_invalid_transition")
            conn.execute(
                "UPDATE donations SET matched_request_id = ?, updated_at = ? WHERE id = ?",
                (req["id"], ts, don["id"]),
            )
            conn.execute(
                "UPDATE family_requests SET linked_donation_id = ?, updated_at = ? WHERE id = ?",
                (don["id"], ts, req["id"]),
            )

        conn.execute(
            """
            UPDATE matches
            SET review_status = ?, reviewed_by = ?, review_note = ?, reviewed_at = ?
            WHERE id = ?
            """,
            (decision, admin["id"], (note or "").strip()[:300], ts, int(match_id)),
        )
        log_activity(
            conn,
            "match",
            int(match_id),
            "REVIEW",
            old_status,
            decision,
            admin["id"],
            admin["role"],
            (note or "").strip()[:300],
        )


def list_matches_admin(actor: dict[str, Any], db_path: Path | None = None) -> list[dict[str, Any]]:
    if actor.get("role") != "Admin":
        raise ServiceError("unauthorized")
    return query_all(
        """
        SELECT m.id, m.donation_id, d.food_name, d.location AS donation_location,
               m.request_id, r.request_type, r.location AS request_location, r.urgency,
               m.score, m.explanation, m.engine, m.review_status, m.review_note,
               m.reviewed_at, m.created_at
        FROM matches m
        JOIN donations d ON d.id = m.donation_id
        JOIN family_requests r ON r.id = m.request_id
        ORDER BY m.id DESC
        """,
        db_path=db_path,
    )
