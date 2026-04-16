"""Append-only audit trail in the auth SQLite DB (no passwords or token values)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import auth_db


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(
    *,
    actor_user_id: int | None,
    actor_email: str | None,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """
    Best-effort insert; failures are swallowed so audit never breaks primary flows.

    ``details`` must not contain secrets (passwords, raw tokens).
    """
    details_json: str | None = None
    if details:
        try:
            details_json = json.dumps(details, separators=(",", ":"))
        except (TypeError, ValueError):
            details_json = None
    em = None
    if actor_email is not None and str(actor_email).strip():
        em = str(actor_email).strip()
    tt = str(target_type).strip() if target_type else None
    tid = str(target_id).strip() if target_id else None
    try:
        with auth_db.connection() as conn:
            conn.execute(
                """
                INSERT INTO audit_events (
                  created_at, actor_user_id, actor_email, action, target_type, target_id, details
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_iso(),
                    actor_user_id,
                    em,
                    str(action),
                    tt or None,
                    tid or None,
                    details_json,
                ),
            )
            conn.commit()
    except Exception:
        pass


def audit_v1_class(
    user: dict[str, Any],
    payload: dict[str, Any],
    legacy_result: dict[str, Any],
) -> None:
    if not legacy_result.get("ok"):
        return
    uid = int(user["id"])
    email = str(user.get("email") or "")
    act = str(payload.get("action") or "").strip().lower()
    if act == "create":
        classes = legacy_result.get("classes") or []
        last = classes[-1] if classes else {}
        cid = str(last.get("id") or "")
        record(
            actor_user_id=uid,
            actor_email=email,
            action="class_created",
            target_type="class",
            target_id=cid or None,
            details={"name": last.get("name")} if last.get("name") else None,
        )
    elif act == "delete":
        record(
            actor_user_id=uid,
            actor_email=email,
            action="class_deleted",
            target_type="class",
            target_id=str(payload.get("id") or "") or None,
            details=None,
        )
    elif act == "clear_all":
        record(
            actor_user_id=uid,
            actor_email=email,
            action="classes_cleared",
            target_type="classes",
            target_id="*",
            details=None,
        )


def audit_v1_attendance(
    user: dict[str, Any],
    payload: dict[str, Any],
    legacy_result: dict[str, Any],
) -> None:
    if not legacy_result.get("ok"):
        return
    uid = int(user["id"])
    email = str(user.get("email") or "")
    act = str(payload.get("action") or "").strip().lower()
    if act == "start":
        cid = str(payload.get("class_id") or "").strip()
        record(
            actor_user_id=uid,
            actor_email=email,
            action="attendance_started",
            target_type="attendance",
            target_id=None,
            details={"class_id": cid} if cid else None,
        )
    elif act == "end":
        record(
            actor_user_id=uid,
            actor_email=email,
            action="attendance_ended",
            target_type="attendance",
            target_id=None,
            details=None,
        )
