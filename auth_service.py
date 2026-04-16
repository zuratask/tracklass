"""
User auth: login, opaque tokens (hashed in SQLite), and Bearer access validation.

- ``POST /api/v1/auth/login``, ``/auth/refresh``, and ``/auth/logout`` are public JSON endpoints.
- ``POST /api/v1/auth/change-password`` requires ``Authorization: Bearer <access_token>`` (no role beyond an active user).
- Other ``/api/v1/*`` routes require ``Authorization: Bearer <access_token>`` plus
  minimal role checks (see ``role_can_read_poll`` / ``role_can_mutate_v1``).
"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

import api
import audit_log
import auth_db
import auth_password
import config


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_token(raw: str) -> str:
    """Store only SHA-256 hex of opaque bearer strings (random high-entropy inputs)."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# Roles persisted on users; unknown values are rejected at request time.
_VALID_ROLES = frozenset({"viewer", "instructor", "admin"})


def normalized_role(role: str | None) -> str | None:
    if role is None:
        return None
    r = str(role).strip().lower()
    return r if r in _VALID_ROLES else None


def role_can_read_poll(role: str | None) -> bool:
    """viewer, instructor, and admin may call GET /api/v1/poll."""
    return normalized_role(role) is not None


def role_can_mutate_v1(role: str | None) -> bool:
    """POST /api/v1/class and /api/v1/attendance: instructor or admin only."""
    r = normalized_role(role)
    return r in ("instructor", "admin")


def _parse_expires_utc(s: str) -> datetime:
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    return datetime.fromisoformat(t).astimezone(timezone.utc)


def resolve_authorization_header(
    authorization: str | None,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """
    Validate ``Authorization: Bearer <access_token>`` against ``auth_tokens``.

    Returns ``(user, None, 200)`` on success. ``user`` has keys ``id``, ``email``, ``role``
    (normalized). On failure, ``(None, error_code, http_status)``.
    """
    if authorization is None or not str(authorization).strip():
        return None, "missing_bearer_token", 401
    parts = str(authorization).strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None, "invalid_authorization", 401
    raw = parts[1].strip()
    if not raw:
        return None, "missing_bearer_token", 401
    th = _hash_token(raw)
    with auth_db.connection() as conn:
        row = conn.execute(
            """
            SELECT u.id AS id, u.email AS email, u.role AS role, u.is_active AS is_active,
                   t.expires_at AS expires_at, t.revoked AS revoked
            FROM auth_tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.token_hash = ? AND t.kind = 'access'
            """,
            (th,),
        ).fetchone()
    if row is None:
        return None, "invalid_token", 401
    d = auth_db.row_to_dict(row)
    if int(d.get("revoked") or 0) != 0:
        return None, "invalid_token", 401
    if not d.get("is_active"):
        return None, "account_disabled", 403
    try:
        exp = _parse_expires_utc(str(d["expires_at"]))
    except (ValueError, TypeError, KeyError):
        return None, "invalid_token", 401
    if _utc_now() >= exp:
        return None, "token_expired", 401
    role = normalized_role(str(d.get("role", "")))
    if role is None:
        return None, "forbidden", 403
    user = {"id": int(d["id"]), "email": str(d["email"]), "role": role}
    return user, None, 200


def create_user(
    email: str,
    password: str,
    *,
    role: str = "instructor",
) -> int:
    """
    Insert a new active user. Email is normalized to lower-case.

    Intended for tests and operator bootstrap (no HTTP route in this slice).
    """
    em = email.strip().lower()
    if not em or not password:
        raise ValueError("email and password required")
    r = str(role).strip().lower()
    if r not in _VALID_ROLES:
        raise ValueError(f"role must be one of: {', '.join(sorted(_VALID_ROLES))}")
    ph = auth_password.hash_password(password)
    now = _iso(_utc_now())
    with auth_db.connection() as conn:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, role, is_active, created_at) VALUES (?, ?, ?, 1, ?)",
            (em, ph, r, now),
        )
        uid = int(cur.lastrowid)
        conn.commit()
        return uid


def _insert_access_refresh_pair(
    conn: sqlite3.Connection,
    user_id: int,
    session_id: str,
) -> tuple[str, str]:
    """Insert new access + refresh rows; return plaintext tokens."""
    access_raw = secrets.token_urlsafe(32)
    refresh_raw = secrets.token_urlsafe(48)
    access_hash = _hash_token(access_raw)
    refresh_hash = _hash_token(refresh_raw)
    now = _utc_now()
    access_exp = now + timedelta(seconds=config.ACCESS_TOKEN_TTL_SEC)
    refresh_exp = now + timedelta(seconds=config.REFRESH_TOKEN_TTL_SEC)
    cnow = _iso(now)
    conn.execute(
        """INSERT INTO auth_tokens (user_id, kind, token_hash, created_at, expires_at, revoked, session_id)
           VALUES (?, 'access', ?, ?, ?, 0, ?)""",
        (user_id, access_hash, cnow, _iso(access_exp), session_id),
    )
    conn.execute(
        """INSERT INTO auth_tokens (user_id, kind, token_hash, created_at, expires_at, revoked, session_id)
           VALUES (?, 'refresh', ?, ?, ?, 0, ?)""",
        (user_id, refresh_hash, cnow, _iso(refresh_exp), session_id),
    )
    return access_raw, refresh_raw


def login(
    payload: dict[str, Any], client_ip: str | None = None
) -> tuple[dict[str, Any], int]:
    """
    Validate email/password and return (v1 JSON body, HTTP status).

    On success, inserts access + refresh token rows (hashed) and returns plaintext
    tokens once in the response body (inside data).

    ``client_ip`` is used for optional in-memory rate limiting (failed attempts only).
    """
    import login_rate_limit

    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")

    retry_after = login_rate_limit.check_login_blocked(
        client_ip, email if email else None
    )
    if retry_after is not None:
        audit_log.record(
            actor_user_id=None,
            actor_email=None,
            action="login_rate_limited",
            target_type="login_rate_limit",
            target_id=None,
            details={"retry_after_seconds": retry_after},
        )
        return (
            api.v1_error(
                code="too_many_attempts",
                message="Too many failed sign-in attempts. Try again later.",
                meta_extra={"retry_after_seconds": retry_after},
            ),
            429,
        )

    if not email or not password:
        return api.v1_error(code="email_and_password_required"), 200

    with auth_db.connection() as conn:
        row = conn.execute(
            "SELECT id, email, password_hash, role, is_active FROM users WHERE email = ?",
            (email,),
        ).fetchone()
        if row is None:
            login_rate_limit.record_login_failure(client_ip, email)
            return api.v1_error(code="invalid_credentials"), 401
        u = auth_db.row_to_dict(row)
        if not u.get("is_active"):
            login_rate_limit.record_login_failure(client_ip, email)
            return api.v1_error(code="invalid_credentials"), 401
        if not auth_password.verify_password(password, str(u["password_hash"])):
            login_rate_limit.record_login_failure(client_ip, email)
            return api.v1_error(code="invalid_credentials"), 401

        session_id = secrets.token_hex(16)
        access_raw, refresh_raw = _insert_access_refresh_pair(conn, int(u["id"]), session_id)
        conn.commit()

    login_rate_limit.clear_login_attempts(client_ip, email)

    audit_log.record(
        actor_user_id=int(u["id"]),
        actor_email=str(u["email"]),
        action="login",
        target_type="user",
        target_id=str(u["id"]),
        details=None,
    )

    role = normalized_role(str(u.get("role", "")))
    data = {
        "access_token": access_raw,
        "refresh_token": refresh_raw,
        "token_type": "Bearer",
        "expires_in": int(config.ACCESS_TOKEN_TTL_SEC),
        "user": {
            "id": u["id"],
            "email": u["email"],
            "role": role if role is not None else str(u["role"]),
        },
    }
    return api.v1_success(data), 200


def refresh_tokens(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """
    Exchange a valid refresh token for a new access + refresh pair (refresh rotated).

    Revokes the previous session: all rows sharing ``session_id`` when set; otherwise
    the matched refresh row plus all active access tokens for that user (legacy rows).
    """
    raw = str(payload.get("refresh_token") or "").strip()
    if not raw:
        return api.v1_error(code="refresh_token_required"), 200

    rh = _hash_token(raw)
    with auth_db.connection() as conn:
        row = conn.execute(
            """
            SELECT t.id AS id, t.user_id AS user_id, t.session_id AS session_id,
                   t.expires_at AS expires_at, t.revoked AS revoked,
                   u.email AS email, u.role AS role, u.is_active AS is_active
            FROM auth_tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.token_hash = ? AND t.kind = 'refresh'
            """,
            (rh,),
        ).fetchone()
        if row is None:
            return api.v1_error(code="invalid_refresh_token"), 401
        d = auth_db.row_to_dict(row)
        if int(d.get("revoked") or 0) != 0:
            return api.v1_error(code="refresh_token_revoked"), 401
        if not d.get("is_active"):
            return api.v1_error(code="account_disabled"), 403
        try:
            exp = _parse_expires_utc(str(d["expires_at"]))
        except (ValueError, TypeError, KeyError):
            return api.v1_error(code="invalid_refresh_token"), 401
        if _utc_now() >= exp:
            return api.v1_error(code="refresh_token_expired"), 401
        role = normalized_role(str(d.get("role", "")))
        if role is None:
            return api.v1_error(code="forbidden"), 403

        uid = int(d["user_id"])
        sid = str(d.get("session_id") or "")
        rid = int(d["id"])

        if sid:
            conn.execute(
                "UPDATE auth_tokens SET revoked = 1 WHERE session_id = ? AND revoked = 0",
                (sid,),
            )
        else:
            conn.execute("UPDATE auth_tokens SET revoked = 1 WHERE id = ?", (rid,))
            conn.execute(
                """UPDATE auth_tokens SET revoked = 1
                   WHERE user_id = ? AND kind = 'access' AND revoked = 0""",
                (uid,),
            )

        new_sid = secrets.token_hex(16)
        access_raw, refresh_raw = _insert_access_refresh_pair(conn, uid, new_sid)
        conn.commit()

    data = {
        "access_token": access_raw,
        "refresh_token": refresh_raw,
        "token_type": "Bearer",
        "expires_in": int(config.ACCESS_TOKEN_TTL_SEC),
        "user": {"id": uid, "email": str(d["email"]), "role": role},
    }
    return api.v1_success(data), 200


def logout(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Revoke refresh session (and paired access rows when session_id is set)."""
    raw = str(payload.get("refresh_token") or "").strip()
    if not raw:
        return api.v1_error(code="refresh_token_required"), 200

    rh = _hash_token(raw)
    with auth_db.connection() as conn:
        row = conn.execute(
            """
            SELECT t.id AS id, t.user_id AS user_id, t.session_id AS session_id,
                   t.revoked AS revoked, u.email AS user_email
            FROM auth_tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.token_hash = ? AND t.kind = 'refresh'
            """,
            (rh,),
        ).fetchone()
        if row is None:
            return api.v1_error(code="invalid_refresh_token"), 401
        d = auth_db.row_to_dict(row)
        if int(d.get("revoked") or 0) != 0:
            return api.v1_error(code="refresh_token_revoked"), 401

        uid = int(d["user_id"])
        sid = str(d.get("session_id") or "")
        rid = int(d["id"])
        if sid:
            conn.execute(
                "UPDATE auth_tokens SET revoked = 1 WHERE session_id = ? AND revoked = 0",
                (sid,),
            )
        else:
            conn.execute("UPDATE auth_tokens SET revoked = 1 WHERE id = ?", (rid,))
            conn.execute(
                """UPDATE auth_tokens SET revoked = 1
                   WHERE user_id = ? AND kind = 'access' AND revoked = 0""",
                (uid,),
            )
        conn.commit()

    audit_log.record(
        actor_user_id=uid,
        actor_email=str(d.get("user_email") or ""),
        action="logout",
        target_type="session",
        target_id=sid or str(rid),
        details=None,
    )

    return api.v1_success({"logged_out": True}), 200


def change_password(
    authorization: str | None, payload: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """
    Authenticated user changes their own password.

    Verifies ``current_password``, validates ``new_password`` (min 8 chars, must
    differ from current), updates scrypt hash, revokes **all** auth tokens for
    this user (every session). Caller should discard stored tokens and re-login.
    """
    user, err, st = resolve_authorization_header(authorization)
    if err:
        return api.v1_error(code=err), st

    current = str(payload.get("current_password") or "")
    new_pw = str(payload.get("new_password") or "")
    if not current:
        return api.v1_error(code="current_password_required"), 200
    if not new_pw:
        return api.v1_error(code="new_password_required"), 200
    if len(new_pw) < 8:
        return api.v1_error(code="new_password_too_short"), 200
    if new_pw == current:
        return api.v1_error(code="new_password_must_differ"), 200

    uid = int(user["id"])
    with auth_db.connection() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?",
            (uid,),
        ).fetchone()
        if row is None:
            return api.v1_error(code="user_not_found"), 404
        ph = str(auth_db.row_to_dict(row)["password_hash"])
        if not auth_password.verify_password(current, ph):
            return api.v1_error(code="invalid_current_password"), 200
        new_hash = auth_password.hash_password(new_pw)
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (new_hash, uid),
        )
        _revoke_all_tokens_for_user(conn, uid)
        conn.commit()

    audit_log.record(
        actor_user_id=uid,
        actor_email=str(user.get("email") or ""),
        action="password_changed",
        target_type="user",
        target_id=str(uid),
        details=None,
    )
    return api.v1_success(
        {
            "password_changed": True,
            "all_sessions_revoked": True,
        }
    ), 200


def require_admin_from_header(
    authorization: str | None,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Return admin user dict (same shape as resolve) or (None, error_code, status)."""
    user, err, st = resolve_authorization_header(authorization)
    if err:
        return None, err, st
    if user.get("role") != "admin":
        return None, "forbidden", 403
    return user, None, 200


def _revoke_all_tokens_for_user(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute(
        "UPDATE auth_tokens SET revoked = 1 WHERE user_id = ? AND revoked = 0",
        (user_id,),
    )


def _user_row_public(conn: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT id, email, role, is_active, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    d = auth_db.row_to_dict(row)
    role = normalized_role(str(d.get("role", "")))
    return {
        "id": int(d["id"]),
        "email": str(d["email"]),
        "role": role if role is not None else str(d["role"]),
        "is_active": bool(d.get("is_active")),
        "created_at": str(d.get("created_at", "")),
    }


def admin_list_users(authorization: str | None) -> tuple[dict[str, Any], int]:
    _, err, st = require_admin_from_header(authorization)
    if err:
        return api.v1_error(code=err), st
    with auth_db.connection() as conn:
        rows = conn.execute(
            "SELECT id, email, role, is_active, created_at FROM users ORDER BY id ASC"
        ).fetchall()
    users = []
    for row in rows:
        d = auth_db.row_to_dict(row)
        role = normalized_role(str(d.get("role", "")))
        users.append(
            {
                "id": int(d["id"]),
                "email": str(d["email"]),
                "role": role if role is not None else str(d["role"]),
                "is_active": bool(d.get("is_active")),
                "created_at": str(d.get("created_at", "")),
            }
        )
    return api.v1_success({"users": users}), 200


def admin_create_user(
    authorization: str | None, payload: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    admin, err, st = require_admin_from_header(authorization)
    if err:
        return api.v1_error(code=err), st
    actor_id = int(admin["id"])
    actor_email = str(admin.get("email") or "")
    del admin
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    role = str(payload.get("role") or "instructor").strip().lower()
    if not email or not password:
        return api.v1_error(code="email_and_password_required"), 200
    try:
        uid = create_user(email, password, role=role)
    except ValueError as ex:
        return api.v1_error(code="invalid_request", message=str(ex)), 200
    except sqlite3.IntegrityError:
        return api.v1_error(code="email_already_exists"), 200

    with auth_db.connection() as conn:
        u = _user_row_public(conn, uid)
    assert u is not None
    audit_log.record(
        actor_user_id=actor_id,
        actor_email=actor_email,
        action="user_created",
        target_type="user",
        target_id=str(uid),
        details={"email": email, "role": role},
    )
    return api.v1_success({"user": u}), 200


def admin_set_user_active(
    authorization: str | None,
    target_user_id: int,
    *,
    active: bool,
) -> tuple[dict[str, Any], int]:
    admin, err, st = require_admin_from_header(authorization)
    if err:
        return api.v1_error(code=err), st
    if int(admin["id"]) == int(target_user_id) and not active:
        return api.v1_error(code="cannot_disable_self"), 403

    with auth_db.connection() as conn:
        pre = conn.execute(
            "SELECT email FROM users WHERE id = ?",
            (target_user_id,),
        ).fetchone()
        if pre is None:
            return api.v1_error(code="user_not_found"), 404
        target_email = str(pre["email"] or "")
        cur = conn.execute(
            "UPDATE users SET is_active = ? WHERE id = ?",
            (1 if active else 0, target_user_id),
        )
        if cur.rowcount == 0:
            return api.v1_error(code="user_not_found"), 404
        if not active:
            _revoke_all_tokens_for_user(conn, target_user_id)
        conn.commit()
        u = _user_row_public(conn, target_user_id)
    assert u is not None
    audit_log.record(
        actor_user_id=int(admin["id"]),
        actor_email=str(admin.get("email") or ""),
        action="user_enabled" if active else "user_disabled",
        target_type="user",
        target_id=str(target_user_id),
        details={"email": target_email},
    )
    return api.v1_success({"user": u}), 200


def admin_set_user_role(
    authorization: str | None,
    target_user_id: int,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    admin, err, st = require_admin_from_header(authorization)
    if err:
        return api.v1_error(code=err), st
    actor_id = int(admin["id"])
    actor_email = str(admin.get("email") or "")
    del admin
    new_role = normalized_role(str(payload.get("role") or ""))
    if new_role is None:
        return api.v1_error(code="invalid_role"), 200

    with auth_db.connection() as conn:
        pre = conn.execute(
            "SELECT email, role FROM users WHERE id = ?",
            (target_user_id,),
        ).fetchone()
        if pre is None:
            return api.v1_error(code="user_not_found"), 404
        old_role = str(pre["role"] or "")
        target_email = str(pre["email"] or "")
        cur = conn.execute(
            "UPDATE users SET role = ? WHERE id = ?",
            (new_role, target_user_id),
        )
        if cur.rowcount == 0:
            return api.v1_error(code="user_not_found"), 404
        conn.commit()
        u = _user_row_public(conn, target_user_id)
    assert u is not None
    audit_log.record(
        actor_user_id=actor_id,
        actor_email=actor_email,
        action="user_role_changed",
        target_type="user",
        target_id=str(target_user_id),
        details={"email": target_email, "from_role": old_role, "to_role": new_role},
    )
    return api.v1_success({"user": u}), 200


def admin_list_audit(
    authorization: str | None, *, limit: int = 100
) -> tuple[dict[str, Any], int]:
    """Admin-only: recent audit rows (newest first)."""
    import json

    _, err, st = require_admin_from_header(authorization)
    if err:
        return api.v1_error(code=err), st
    lim = max(1, min(500, int(limit)))
    with auth_db.connection() as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, actor_user_id, actor_email, action, target_type, target_id, details
            FROM audit_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()
    events: list[dict[str, Any]] = []
    for row in rows:
        d = auth_db.row_to_dict(row)
        raw_det = d.get("details")
        parsed: dict[str, Any] | None = None
        if raw_det is not None and str(raw_det).strip():
            try:
                parsed = json.loads(str(raw_det))
            except json.JSONDecodeError:
                parsed = None
        aid = d.get("actor_user_id")
        events.append(
            {
                "id": int(d["id"]),
                "created_at": str(d["created_at"]),
                "actor_user_id": int(aid) if aid is not None else None,
                "actor_email": d.get("actor_email"),
                "action": str(d["action"]),
                "target_type": d.get("target_type"),
                "target_id": d.get("target_id"),
                "details": parsed,
            }
        )
    return api.v1_success({"events": events}), 200


def try_dispatch_admin_audit(
    method: str,
    path: str,
    authorization: str | None,
) -> tuple[dict[str, Any], int] | None:
    """GET /api/v1/admin/audit — returns None if path does not match."""
    from urllib.parse import parse_qs, urlparse

    pu = urlparse(path)
    p = (pu.path or "/").rstrip("/") or "/"
    if p != "/api/v1/admin/audit":
        return None
    if method != "GET":
        return api.v1_error(code="method_not_allowed"), 405
    qs = parse_qs(pu.query or "")
    limit = 100
    if qs.get("limit"):
        try:
            limit = int(qs["limit"][0])
        except (ValueError, TypeError, IndexError):
            limit = 100
    return admin_list_audit(authorization, limit=limit)


def try_dispatch_admin_users(
    method: str,
    path: str,
    authorization: str | None,
    payload: dict[str, Any] | None,
) -> tuple[dict[str, Any], int] | None:
    """
    Handle /api/v1/admin/users* routes. Returns None if the path is not under this prefix.
    """
    base = "/api/v1/admin/users"
    p = path.rstrip("/") or "/"
    if p != base and not p.startswith(base + "/"):
        return None

    if p == base:
        if method == "GET":
            return admin_list_users(authorization)
        if method == "POST":
            return admin_create_user(authorization, payload or {})
        return api.v1_error(code="method_not_allowed"), 405

    rest = p[len(base) + 1 :]
    parts = rest.split("/")
    if len(parts) != 2:
        return api.v1_error(code="not_found"), 404
    action = parts[1].strip().lower()
    try:
        uid = int(parts[0])
    except ValueError:
        return api.v1_error(code="not_found"), 404

    if method != "POST":
        return api.v1_error(code="method_not_allowed"), 405

    if action == "disable":
        return admin_set_user_active(authorization, uid, active=False)
    if action == "enable":
        return admin_set_user_active(authorization, uid, active=True)
    if action == "role":
        return admin_set_user_role(authorization, uid, payload or {})

    return api.v1_error(code="not_found"), 404
