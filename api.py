"""
JSON HTTP API boundary (stdlib only).

Legacy routes (unchanged for clients):
  GET  /api/poll
  POST /api/class
  POST /api/attendance

Parallel versioned JSON routes (same behavior as legacy; envelope via :func:`v1_success` / :func:`v1_error`):
  GET  /api/v1/poll
  POST /api/v1/class
  POST /api/v1/attendance
  POST /api/v1/auth/login|refresh|logout  (public JSON auth)
  POST /api/v1/auth/change-password  (Bearer; change own password — see :func:`post_v1_auth_change_password`)
  GET|POST /api/v1/admin/users*  (Bearer; ``admin`` only — see :func:`dispatch_v1_admin_users`).
  GET  /api/v1/admin/audit  (Bearer; ``admin`` only — read-only audit log; see :func:`dispatch_v1_admin_audit`).
  Other protected v1 routes require ``Authorization: Bearer`` (see auth_service).

Human-readable contract: **docs/API_V1.md**. Machine-oriented route list: :data:`V1_ROUTE_TABLE`.

Response shape inventory (legacy — do not change lightly; many clients rely on these):

* **GET /api/poll** — Large JSON **domain snapshot** only: no top-level ``ok`` / ``error``
  envelope; mix of top-level scalars (``entry``, ``exit``, …) and nested objects
  (``camera``, ``session``, …). Errors are HTTP-level only.

* **POST /api/class** — Small **action result** objects: ``{"ok": true, "classes": [...]}``
  on success; ``{"ok": false, "error": "<snake_case_reason>"}`` for validation /
  unknown actions. Auth failures: **403** with ``{"ok": false, "error": "forbidden"}``.
  Malformed JSON: **200** with ``{"ok": false, "error": "bad_json"}`` (historical).

* **POST /api/attendance** — Same transport errors as ``/api/class``; body
  ``{"ok": true}`` on success or ``{"ok": false, "error": "unknown_action"}``;
  no ``classes`` key (unlike class POST).

* **POST /SendAlarmData** — **Not JSON**: ``text/plain`` body ``OK`` on success;
  cameras expect this literal response.

Versioned **/api/v1/** JSON routes use :func:`v1_success` / :func:`v1_error` (see
:func:`v1_poll_response`, :func:`v1_response_from_class_legacy`,
:func:`v1_response_from_attendance_legacy`); legacy ``/api/*`` paths stay unchanged.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any

# --- Route constants (single place for path strings used by handlers) ---
ROUTE_POLL = "/api/poll"
ROUTE_CLASS = "/api/class"
ROUTE_ATTENDANCE = "/api/attendance"

# Versioned JSON API prefix (parallel routes; legacy /api/* unchanged).
API_V1_PREFIX = "/api/v1"
ROUTE_V1_POLL = f"{API_V1_PREFIX}/poll"
ROUTE_V1_CLASS = f"{API_V1_PREFIX}/class"
ROUTE_V1_ATTENDANCE = f"{API_V1_PREFIX}/attendance"
ROUTE_V1_AUTH_LOGIN = f"{API_V1_PREFIX}/auth/login"
ROUTE_V1_AUTH_REFRESH = f"{API_V1_PREFIX}/auth/refresh"
ROUTE_V1_AUTH_LOGOUT = f"{API_V1_PREFIX}/auth/logout"
ROUTE_V1_AUTH_CHANGE_PASSWORD = f"{API_V1_PREFIX}/auth/change-password"
ROUTE_V1_ADMIN_USERS = f"{API_V1_PREFIX}/admin/users"
ROUTE_V1_ADMIN_AUDIT = f"{API_V1_PREFIX}/admin/audit"

# (method, path) pairs for /api/v1 — keep in sync with docs/API_V1.md.
V1_ROUTE_TABLE: tuple[tuple[str, str], ...] = (
    ("GET", ROUTE_V1_POLL),
    ("POST", ROUTE_V1_CLASS),
    ("POST", ROUTE_V1_ATTENDANCE),
    ("POST", ROUTE_V1_AUTH_LOGIN),
    ("POST", ROUTE_V1_AUTH_REFRESH),
    ("POST", ROUTE_V1_AUTH_LOGOUT),
    ("POST", ROUTE_V1_AUTH_CHANGE_PASSWORD),
    ("GET", ROUTE_V1_ADMIN_USERS),
    ("POST", ROUTE_V1_ADMIN_USERS),
    ("GET", ROUTE_V1_ADMIN_AUDIT),
)

# GeoVision camera notification (not JSON API; path constant for clarity in handlers).
ROUTE_SEND_ALARM = "/SendAlarmData"


def is_send_alarm_path(path: str) -> bool:
    return path == ROUTE_SEND_ALARM or path.startswith(f"{ROUTE_SEND_ALARM}?")


def v1_path(suffix: str) -> str:
    """
    Build a path under API_V1_PREFIX (e.g. for clients or future route tables).

    Examples: ``v1_path("poll")`` -> ``/api/v1/poll``; ``v1_path("/classes")`` -> ``/api/v1/classes``.
    """
    base = API_V1_PREFIX.rstrip("/")
    rest = (suffix or "").strip()
    if not rest:
        return base
    if not rest.startswith("/"):
        rest = "/" + rest
    return base + rest


def v1_success(data: dict[str, Any], *, api_version: str = "1") -> dict[str, Any]:
    """
    Standard JSON success envelope for **future** ``/api/v1/*`` routes only.

    Legacy ``/api/poll``, ``/api/class``, and ``/api/attendance`` must keep their
    current bodies unchanged; do not substitute this helper there.
    """
    return {"ok": True, "data": data, "meta": {"api_version": api_version}}


def v1_error(
    *,
    code: str,
    message: str = "",
    api_version: str = "1",
    meta_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Standard JSON error envelope for **future** ``/api/v1/*`` routes only.

    Differs from legacy mutators, which use a string value for ``error`` (e.g.
    ``"forbidden"``, ``"bad_json"``).
    """
    err: dict[str, Any] = {"code": code}
    if message:
        err["message"] = message
    meta: dict[str, Any] = {"api_version": api_version}
    if meta_extra:
        for k, v in meta_extra.items():
            meta[k] = v
    return {"ok": False, "error": err, "meta": meta}


def dumps_json(obj: dict[str, Any]) -> bytes:
    """Encode API JSON exactly as before (compact separators, UTF-8)."""
    return json.dumps(obj, separators=(",", ":")).encode("utf-8")


def get_poll_state() -> dict[str, Any]:
    """Payload for GET /api/poll."""
    import app as app_mod

    return app_mod._build_poll_state()


def post_class_action(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Handle POST /api/class JSON body (already parsed).
    Returns the response dict only; persistence uses app._load / app._save.
    """
    import app as app_mod

    action = str(payload.get("action") or "").strip().lower()
    cur = app_mod._load()
    classes = cur.get("classes")
    if not isinstance(classes, list):
        classes = []

    if action == "create":
        name = str(payload.get("name") or "").strip()
        stime = str(payload.get("start_time") or "").strip()
        etime = str(payload.get("end_time") or "").strip()
        if not name or not stime or not etime:
            return {"ok": False, "error": "name_start_and_end_required"}
        if stime >= etime:
            return {"ok": False, "error": "end_must_be_after_start"}
        entry = {
            "id": secrets.token_hex(8),
            "name": name[:200],
            "start_time": stime[:120],
            "end_time": etime[:120],
            "created_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S UTC"
            ),
        }
        classes.append(entry)
        if len(classes) > 200:
            classes = classes[-200:]
        cur["classes"] = classes
        app_mod._save(cur)
        return {"ok": True, "classes": classes}

    if action == "delete":
        cid = str(payload.get("id") or "")
        cur["classes"] = [c for c in classes if str(c.get("id")) != cid]
        app_mod._save(cur)
        return {"ok": True, "classes": cur["classes"]}

    if action == "clear_all":
        cur["classes"] = []
        app_mod._save(cur)
        return {"ok": True, "classes": []}

    return {"ok": False, "error": "unknown_action"}


def post_attendance_action(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Handle POST /api/attendance JSON body (already parsed).
    Mirrors deprecated GET /?attendance=start|end semantics (including optional class_id).
    """
    import app as app_mod

    action = str(payload.get("action") or "").strip().lower()
    if action == "start":
        cur0 = app_mod._load()
        att0 = cur0.get("attendance") or {}
        if not att0.get("active"):
            cid = str(payload.get("class_id") or "").strip()
            if cid and app_mod._class_id_exists(cur0, cid):
                app_mod._attendance_start(cid)
            else:
                app_mod._attendance_start()
        return {"ok": True}
    if action == "end":
        app_mod._attendance_end()
        return {"ok": True}
    return {"ok": False, "error": "unknown_action"}


def v1_poll_response() -> dict[str, Any]:
    """JSON body for GET /api/v1/poll: same snapshot as legacy poll, wrapped in v1_success."""
    return v1_success(get_poll_state())


def v1_response_from_class_legacy(legacy: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """
    Map post_class_action() return dict to a v1 envelope.

    HTTP status is always 200 for these logical outcomes (matches legacy class POST).
    Caller sends 403 for forbidden before invoking post_class_action.
    """
    if legacy.get("ok") is True:
        inner = {k: v for k, v in legacy.items() if k != "ok"}
        return v1_success(inner), 200
    return v1_error(code=str(legacy.get("error", "unknown_action"))), 200


def v1_response_from_attendance_legacy(legacy: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Map post_attendance_action() return dict to a v1 envelope (HTTP 200 for outcomes here)."""
    if legacy.get("ok") is True:
        return v1_success({}), 200
    return v1_error(code=str(legacy.get("error", "unknown_action"))), 200


def post_v1_auth_login(
    payload: dict[str, Any], client_ip: str | None = None
) -> tuple[dict[str, Any], int]:
    """POST /api/v1/auth/login — returns (v1 JSON body, HTTP status)."""
    import auth_service

    return auth_service.login(payload, client_ip=client_ip)


def post_v1_auth_refresh(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """POST /api/v1/auth/refresh — returns (v1 JSON body, HTTP status)."""
    import auth_service

    return auth_service.refresh_tokens(payload)


def post_v1_auth_logout(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """POST /api/v1/auth/logout — returns (v1 JSON body, HTTP status)."""
    import auth_service

    return auth_service.logout(payload)


def post_v1_auth_change_password(
    authorization: str | None, payload: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """POST /api/v1/auth/change-password — Bearer required; returns (v1 JSON body, HTTP status)."""
    import auth_service

    return auth_service.change_password(authorization, payload)


def dispatch_v1_admin_users(
    method: str,
    path: str,
    authorization: str | None,
    payload: dict[str, Any] | None,
) -> tuple[dict[str, Any], int] | None:
    """GET/POST /api/v1/admin/users* — returns None if path does not match."""
    import auth_service

    return auth_service.try_dispatch_admin_users(method, path, authorization, payload)


def dispatch_v1_admin_audit(
    method: str,
    path: str,
    authorization: str | None,
) -> tuple[dict[str, Any], int] | None:
    """GET /api/v1/admin/audit — returns None if path does not match."""
    import auth_service

    return auth_service.try_dispatch_admin_audit(method, path, authorization)


def parse_json_object(raw: str) -> dict[str, Any] | None:
    """Parse a JSON object; return None on failure (caller sends bad_json)."""
    try:
        out = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(out, dict):
        return None
    return out
