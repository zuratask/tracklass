#!/usr/bin/env python3
"""Minimal GeoVision HTTP POST receiver: /SendAlarmData + simple counter page."""
from __future__ import annotations

import html
import json
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlparse

import api
import attendance
import auth_service
import config
import handlers
import parse_gv
import schedule
import state_store

LISTEN = config.LISTEN
PORT = config.PORT


def _last_post_age_seconds(st: dict) -> int | None:
    """Seconds since last camera POST (UTC), or None if unknown."""
    lp = st.get("last_post")
    if not lp or not isinstance(lp, str):
        return None
    s = lp.replace(" UTC", "").strip()[:19]
    try:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except ValueError:
        return None


def _ensure_classes(data: dict) -> dict:
    c = data.get("classes")
    if not isinstance(c, list):
        data["classes"] = []
    return data


def _load() -> dict:
    data = state_store.read_state_json()
    if data is None:
        data = {
            "entry": None,
            "exit": None,
            "stay": None,
            "last_post": None,
            "last_len": 0,
            "last_smart": None,
            "last_parse": None,
            "classes": [],
        }
    return _ensure_classes(attendance.ensure_attendance(data))


def _class_id_exists(cur: dict, cid: str) -> bool:
    return attendance.class_id_exists(cur, cid)


def _attendance_start(
    auto_class_id: str | None = None, *, from_scheduler: bool = False
) -> None:
    attendance.attendance_start(
        _load, _save, auto_class_id, from_scheduler=from_scheduler
    )


def _append_attendance_record(rec: dict) -> None:
    state_store.append_attendance_record(rec)


def _read_attendance_history(limit: int = 25) -> list[dict]:
    return state_store.read_attendance_history(limit)


def _attendance_end() -> None:
    attendance.attendance_end(_load, _save)


def _attendance_try_lock_baseline(cur: dict) -> None:
    attendance.try_lock_baseline(cur)


def _class_attendance_display(st: dict) -> tuple[str, str, str]:
    return attendance.class_attendance_display(st)


def _build_poll_state() -> dict:
    """Run scheduler then return fresh state (poll drives auto end/start if thread lags)."""
    _schedule_tick()
    st = _load()
    pr, arr, dep = _class_attendance_display(st)
    att = st.get("attendance") or {}
    tz = schedule.schedule_zone()
    nowz = datetime.now(tz)
    post_age = _last_post_age_seconds(st)
    stale = post_age is None or post_age > 120
    return {
        "entry": st.get("entry"),
        "exit": st.get("exit"),
        "stay": st.get("stay"),
        "camera": {
            "last_post": st.get("last_post"),
            "age_seconds": post_age,
            "stale": stale,
        },
        "schedule": {
            "tz": tz.key,
            "now": nowz.strftime("%Y-%m-%d %H:%M:%S"),
        },
        "class": {"present": pr, "arrived": arr, "departed": dep},
        "session": {
            "active": bool(att.get("active")),
            "started_at": att.get("started_at"),
            "auto_schedule": bool(att.get("schedule_tick_start")),
            "linked_to_class": bool(att.get("auto_from_class_id")),
            "class_id": att.get("auto_from_class_id"),
        },
        "debug": {
            "last_post": st.get("last_post"),
            "last_len": int(st.get("last_len", 0) or 0),
            "last_parse": st.get("last_parse"),
        },
        "attendance_saved": _read_attendance_history(25),
        "classes": st.get("classes") if isinstance(st.get("classes"), list) else [],
    }


def _save(data: dict) -> None:
    state_store.write_state_json(data)


def _append_log(line: str) -> None:
    state_store.append_post_log(line)


def _schedule_tick() -> None:
    schedule.schedule_tick(_load, _save, _append_log)


def _scheduler_loop() -> None:
    while True:
        try:
            _schedule_tick()
        except Exception as ex:
            print("[schedule]", ex)
        time.sleep(schedule.SCHEDULE_INTERVAL_SEC)


def _parse_counts(body: str) -> tuple[bool, str]:
    """
    Try several GeoVision XML shapes. Returns (updated_any_counter, reason).
    """
    cur = _load()
    ok, reason = parse_gv.apply_count_updates(body, cur)
    if ok:
        _attendance_try_lock_baseline(cur)
        _save(cur)
    return ok, reason


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.address_string(), fmt % args))

    def _send_json(self, obj: dict, status: int = 200) -> None:
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _mutation_token_allows_request(self) -> bool:
        if config.mutation_token_required() and not config.verify_mutation_token(
            self.headers.get("X-GV-Receiver-Mutation-Token")
        ):
            self._send_json({"ok": False, "error": "forbidden"}, status=403)
            return False
        return True

    def _mutation_token_allows_request_v1(self) -> bool:
        if config.mutation_token_required() and not config.verify_mutation_token(
            self.headers.get("X-GV-Receiver-Mutation-Token")
        ):
            self._send_json(api.v1_error(code="forbidden"), status=403)
            return False
        return True

    def _handle_class_post(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_CLASS_POST_BYTES:
            self.send_error(413)
            return
        if not self._mutation_token_allows_request():
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json({"ok": False, "error": "bad_json"})
            return
        self._send_json(api.post_class_action(payload))

    def _handle_attendance_post(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_CLASS_POST_BYTES:
            self.send_error(413)
            return
        if not self._mutation_token_allows_request():
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json({"ok": False, "error": "bad_json"})
            return
        self._send_json(api.post_attendance_action(payload))

    def _handle_v1_class_post(self) -> None:
        user, err, st = auth_service.resolve_authorization_header(
            self.headers.get("Authorization")
        )
        if err:
            self._send_json(api.v1_error(code=err), status=st)
            return
        if not auth_service.role_can_mutate_v1(user["role"]):
            self._send_json(api.v1_error(code="forbidden"), status=403)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_CLASS_POST_BYTES:
            self.send_error(413)
            return
        if not self._mutation_token_allows_request_v1():
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json(api.v1_error(code="bad_json"))
            return
        import audit_log

        leg = api.post_class_action(payload)
        if leg.get("ok"):
            audit_log.audit_v1_class(user, payload, leg)
        body, status = api.v1_response_from_class_legacy(leg)
        self._send_json(body, status=status)

    def _handle_v1_attendance_post(self) -> None:
        user, err, st = auth_service.resolve_authorization_header(
            self.headers.get("Authorization")
        )
        if err:
            self._send_json(api.v1_error(code=err), status=st)
            return
        if not auth_service.role_can_mutate_v1(user["role"]):
            self._send_json(api.v1_error(code="forbidden"), status=403)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_CLASS_POST_BYTES:
            self.send_error(413)
            return
        if not self._mutation_token_allows_request_v1():
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json(api.v1_error(code="bad_json"))
            return
        import audit_log

        leg = api.post_attendance_action(payload)
        if leg.get("ok"):
            audit_log.audit_v1_attendance(user, payload, leg)
        body, status = api.v1_response_from_attendance_legacy(leg)
        self._send_json(body, status=status)

    def _handle_v1_auth_login_post(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_AUTH_LOGIN_POST_BYTES:
            self.send_error(413)
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json(api.v1_error(code="bad_json"))
            return
        client_ip = self.client_address[0] if self.client_address else None
        body, status = api.post_v1_auth_login(payload, client_ip=client_ip)
        self._send_json(body, status=status)

    def _handle_v1_auth_refresh_post(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_AUTH_LOGIN_POST_BYTES:
            self.send_error(413)
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json(api.v1_error(code="bad_json"))
            return
        body, status = api.post_v1_auth_refresh(payload)
        self._send_json(body, status=status)

    def _handle_v1_auth_logout_post(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_AUTH_LOGIN_POST_BYTES:
            self.send_error(413)
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json(api.v1_error(code="bad_json"))
            return
        body, status = api.post_v1_auth_logout(payload)
        self._send_json(body, status=status)

    def _handle_v1_auth_change_password_post(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_AUTH_LOGIN_POST_BYTES:
            self.send_error(413)
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
        payload = api.parse_json_object(raw)
        if payload is None:
            self._send_json(api.v1_error(code="bad_json"))
            return
        body, status = api.post_v1_auth_change_password(
            self.headers.get("Authorization"), payload
        )
        self._send_json(body, status=status)

    def do_GET(self):
        pu = urlparse(self.path)
        if pu.path == "/api/poll":
            self._send_json(_build_poll_state())
            return
        out_audit = api.dispatch_v1_admin_audit(
            "GET", self.path, self.headers.get("Authorization")
        )
        if out_audit is not None:
            body, status = out_audit
            self._send_json(body, status=status)
            return
        if pu.path == api.ROUTE_V1_ADMIN_USERS or pu.path.startswith(
            api.ROUTE_V1_ADMIN_USERS + "/"
        ):
            out = api.dispatch_v1_admin_users(
                "GET", pu.path, self.headers.get("Authorization"), None
            )
            assert out is not None
            body, status = out
            self._send_json(body, status=status)
            return
        if pu.path == api.ROUTE_V1_POLL:
            user, err, st = auth_service.resolve_authorization_header(
                self.headers.get("Authorization")
            )
            if err:
                self._send_json(api.v1_error(code=err), status=st)
                return
            if not auth_service.role_can_read_poll(user["role"]):
                self._send_json(api.v1_error(code="forbidden"), status=403)
                return
            self._send_json(api.v1_poll_response())
            return
        if pu.path == "/static/auth_ui.js":
            raw = handlers._auth_ui_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/app_admin.js":
            raw = handlers._app_admin_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/app_ops.js":
            raw = handlers._app_ops_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/account_password.js":
            raw = handlers._account_password_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/login":
            raw = handlers._login_template().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/app":
            raw = handlers.render_app_shell_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        qs = parse_qs(pu.query)
        # Deprecated (kept for backward compatibility): mutating attendance via GET query.
        # Prefer POST /api/attendance with JSON {"action":"start"|"end", ...}.
        att_cmd = (qs.get("attendance") or [None])[0]
        if att_cmd:
            act = att_cmd.strip().lower()
            if act == "start":
                cur0 = _load()
                att0 = cur0.get("attendance") or {}
                if not att0.get("active"):
                    cid_q = (qs.get("class_id") or [None])[0]
                    if cid_q and _class_id_exists(cur0, cid_q.strip()):
                        _attendance_start(cid_q.strip())
                    else:
                        _attendance_start()
            elif act == "end":
                _attendance_end()
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        st = _load()

        def cell(v):
            s = str(v) if v is not None else "—"
            return html.escape(s)

        pr, arr, dep = _class_attendance_display(st)
        pr, arr, dep = html.escape(pr), html.escape(arr), html.escape(dep)
        att = st.get("attendance") or {}

        lp = html.escape(str(st["last_post"])) if st.get("last_post") else ""
        ll = int(st.get("last_len", 0) or 0)
        par = html.escape(str(st.get("last_parse", "—"))) if st.get("last_post") else "—"
        dbg = f"""<div class="debug" id="debug-block">
  <span id="dbg-post">Last POST: {lp or "—"} &middot; {ll} bytes</span><br/>
  <span id="dbg-parse">Parse: {par}</span><br/>
  <code>tail -f /opt/gv-receiver/post.log</code>
</div>"""

        hist1 = _read_attendance_history(1)
        last_sv = hist1[0] if hist1 else None
        saved_cn = ""
        saved_cls_hidden = " hidden"
        if not last_sv:
            saved_when = html.escape("End class to keep last results here.")
            saved_p = saved_a = saved_d = saved_att = "—"
        else:
            saved_when = html.escape(str(last_sv.get("ended_at", "—")))
            saved_p = html.escape(str(last_sv.get("present", "—")))
            saved_a = html.escape(str(last_sv.get("arrived", "—")))
            saved_d = html.escape(str(last_sv.get("departed", "—")))
            _att = last_sv.get("attended", last_sv.get("arrived"))
            saved_att = html.escape(str(_att if _att is not None else "—"))
            nm = last_sv.get("class_name")
            if nm and str(nm).strip():
                saved_cn = html.escape(str(nm).strip())
                saved_cls_hidden = ""

        if config.mutation_token_required():
            mutation_meta_line = (
                '  <meta name="gv-receiver-mutation-token" content="'
                + html.escape(config.MUTATION_TOKEN, quote=True)
                + '"/>\n'
            )
        else:
            mutation_meta_line = ""

        body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
{mutation_meta_line}  <title>Class attendance</title>
  <style>
    :root {{
      --bg-deep: #0e1014;
      --bg-mid: #161a22;
      --stroke: rgba(255, 255, 255, 0.08);
      --text: #eceef3;
      --muted: #9aa3b2;
      --accent: #6eb0ff;
      --accent-dim: rgba(110, 176, 255, 0.14);
      --live: #8be4c8;
      --live-dim: rgba(139, 228, 200, 0.12);
      --warn: #f0c975;
      --danger: #f59b8b;
      --card-fg: #14161c;
      --card-muted: #5c6470;
      --radius-lg: 18px;
      --radius-md: 12px;
      --shadow-card: 0 4px 24px rgba(0, 0, 0, 0.35), 0 0 0 1px rgba(255,255,255,0.06) inset;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      padding: clamp(1rem, 3vw, 1.75rem);
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
      color: var(--text);
      background:
        radial-gradient(120% 80% at 15% -10%, rgba(110, 176, 255, 0.12), transparent 45%),
        radial-gradient(90% 60% at 100% 0%, rgba(139, 228, 200, 0.08), transparent 40%),
        linear-gradient(168deg, var(--bg-deep) 0%, var(--bg-mid) 55%, #12151c 100%);
      -webkit-font-smoothing: antialiased;
    }}
    .page {{
      max-width: 72rem;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
    }}
    .page-header {{
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      justify-content: space-between;
      gap: 1rem 1.5rem;
    }}
    .page-header h1 {{
      margin: 0;
      font-size: clamp(1.35rem, 2.5vw, 1.75rem);
      font-weight: 700;
      letter-spacing: -0.02em;
      line-height: 1.15;
    }}
    .page-header .sub {{
      margin: 0.35rem 0 0 0;
      font-size: 0.875rem;
      color: var(--muted);
      font-weight: 450;
      max-width: 28rem;
      line-height: 1.45;
    }}
    .attendance-tools {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      align-items: center;
    }}
    .attendance-tools a,
    .attendance-tools button.att-tool {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 0.5rem 1.1rem;
      border-radius: 999px;
      font-size: 0.8125rem;
      font-weight: 600;
      text-decoration: none;
      color: var(--text);
      background: rgba(255, 255, 255, 0.08);
      border: 1px solid var(--stroke);
      transition: background 0.15s ease, transform 0.12s ease;
      cursor: pointer;
      font-family: inherit;
    }}
    .attendance-tools a:hover,
    .attendance-tools button.att-tool:hover {{
      background: rgba(255, 255, 255, 0.12);
      transform: translateY(-1px);
    }}
    .attendance-tools a.end,
    .attendance-tools button.att-tool.end {{
      background: rgba(245, 155, 139, 0.18);
      border-color: rgba(245, 155, 139, 0.35);
      color: #ffd4cc;
    }}
    .attendance-tools a.end:hover,
    .attendance-tools button.att-tool.end:hover {{
      background: rgba(245, 155, 139, 0.28);
    }}
    .schedule-clock-banner {{
      margin: 0;
      padding: 0.55rem 0.9rem;
      font-size: 0.84rem;
      color: #c8dff8;
      background: rgba(110, 176, 255, 0.1);
      border-radius: var(--radius-md);
      border: 1px solid rgba(110, 176, 255, 0.2);
      line-height: 1.45;
    }}
    .schedule-clock-banner strong {{
      font-weight: 650;
      color: #eef6ff;
      font-variant-numeric: tabular-nums;
    }}
    .camera-stale-warn {{
      margin: 0;
      padding: 0.55rem 0.9rem;
      font-size: 0.82rem;
      line-height: 1.45;
      color: #ffd4c4;
      background: rgba(255, 120, 80, 0.12);
      border-radius: var(--radius-md);
      border: 1px solid rgba(255, 160, 120, 0.35);
    }}
    .camera-stale-warn code {{
      font-size: 0.78em;
      padding: 0.1em 0.3em;
      border-radius: 4px;
      background: rgba(0, 0, 0, 0.25);
    }}
    .schedule-hint {{
      margin: 0;
      padding: 0.65rem 1rem;
      font-size: 0.8125rem;
      line-height: 1.45;
      color: #c8dff8;
      background: var(--accent-dim);
      border-radius: var(--radius-md);
      border: 1px solid rgba(110, 176, 255, 0.22);
    }}
    .class-builder {{
      padding: 1.1rem 1.2rem 1.15rem;
      border-radius: var(--radius-lg);
      background: rgba(255, 255, 255, 0.035);
      border: 1px solid var(--stroke);
      box-shadow: 0 8px 32px rgba(0, 0, 0, 0.2);
    }}
    .class-builder h2 {{
      margin: 0 0 0.45rem 0;
      font-size: 1rem;
      font-weight: 650;
      color: #f6f7fa;
      letter-spacing: -0.01em;
    }}
    .class-builder .hint {{
      margin: 0 0 0.85rem 0;
      font-size: 0.8rem;
      color: var(--muted);
      line-height: 1.5;
    }}
    .class-builder .hint code {{
      font-size: 0.78em;
      padding: 0.12em 0.35em;
      border-radius: 6px;
      background: rgba(0, 0, 0, 0.25);
      color: #c8d4e8;
    }}
    .class-builder-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      align-items: center;
      margin-bottom: 0.5rem;
    }}
    .class-builder input[type="text"] {{
      flex: 1 1 10rem;
      min-width: 8rem;
      padding: 0.45rem 0.65rem;
      border-radius: var(--radius-md);
      border: 1px solid var(--stroke);
      background: rgba(0, 0, 0, 0.22);
      color: var(--text);
      font-family: inherit;
      font-size: 0.875rem;
    }}
    .class-builder input[type="text"]::placeholder {{
      color: #6b7280;
    }}
    .class-builder input[type="datetime-local"] {{
      padding: 0.4rem 0.55rem;
      border-radius: var(--radius-md);
      border: 1px solid var(--stroke);
      background: rgba(0, 0, 0, 0.22);
      color: var(--text);
      font-family: inherit;
      font-size: 0.8125rem;
    }}
    .class-builder button#btn-add-class {{
      padding: 0.45rem 1rem;
      border-radius: 999px;
      border: none;
      font-weight: 650;
      font-size: 0.8125rem;
      cursor: pointer;
      font-family: inherit;
      background: linear-gradient(135deg, #7eb6ff 0%, #5a9cf5 100%);
      color: #0a0c10;
      box-shadow: 0 2px 12px rgba(90, 156, 245, 0.35);
    }}
    .class-builder button#btn-add-class:hover {{ filter: brightness(1.06); }}
    .class-builder .btn-clear-all {{
      padding: 0.45rem 0.85rem;
      border-radius: 999px;
      border: 1px solid rgba(245, 155, 139, 0.35);
      font-weight: 600;
      font-size: 0.78rem;
      cursor: pointer;
      font-family: inherit;
      background: transparent;
      color: #ffc8be;
    }}
    .class-builder .btn-clear-all:hover {{ background: rgba(245, 155, 139, 0.1); }}
    .class-builder-row-dates {{
      margin-top: 0.25rem;
      align-items: center;
    }}
    .class-builder-row-dates .class-date-label {{
      font-size: 0.72rem;
      font-weight: 600;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.06em;
      min-width: 2.4rem;
    }}
    .class-builder-row-dates .class-date-arrow {{
      font-size: 0.85rem;
      color: #6b7280;
      padding: 0 0.2rem;
    }}
    .cards-row {{
      display: flex;
      flex-direction: row;
      flex-wrap: wrap;
      align-items: stretch;
      gap: 1rem 1.1rem;
    }}
    .class-stack {{
      display: flex;
      flex-direction: column;
      align-items: stretch;
      gap: 1rem;
    }}
    .card {{
      width: min(100%, 17.5rem);
      min-height: 11.5rem;
      box-sizing: border-box;
      border-radius: var(--radius-lg);
      padding: 1rem 1.05rem 0.95rem;
      background: linear-gradient(155deg, #fafbfc 0%, #eef1f6 55%, #e8ecf4 100%);
      color: var(--card-fg);
      box-shadow: var(--shadow-card);
      display: flex;
      flex-direction: column;
      align-items: stretch;
      gap: 0.65rem;
    }}
    .card-title {{
      font-size: 0.68rem;
      font-weight: 700;
      text-align: center;
      letter-spacing: 0.16em;
      text-transform: uppercase;
      color: var(--card-muted);
      padding-bottom: 0.45rem;
      border-bottom: 1px solid rgba(0, 0, 0, 0.07);
    }}
    .stat-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 0.45rem;
      flex: 1;
      align-content: center;
    }}
    .stat-grid.stat-grid-live {{
      grid-template-columns: repeat(2, 1fr);
    }}
    .stat {{
      text-align: center;
      padding: 0.45rem 0.25rem;
      border-radius: var(--radius-md);
      background: rgba(255, 255, 255, 0.65);
      border: 1px solid rgba(0, 0, 0, 0.05);
    }}
    .stat-n {{
      display: block;
      font-size: 1.35rem;
      font-weight: 700;
      letter-spacing: -0.03em;
      line-height: 1.1;
      color: var(--card-fg);
      font-variant-numeric: tabular-nums;
    }}
    .stat-l {{
      display: block;
      margin-top: 0.2rem;
      font-size: 0.62rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--card-muted);
    }}
    .card-class .stat-grid-live .stat:nth-child(1) .stat-n {{ color: #1d6b52; }}
    .card-class .stat-grid-live .stat:nth-child(2) .stat-n {{ color: #2563b8; }}
    .card-class .stat-grid-live .stat:nth-child(3) .stat-n {{ color: #a1623a; }}
    .card-class .stat-grid-live .stat:nth-child(4) .stat-n {{ color: #5b21b6; }}
    .saved-chips {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.35rem;
      justify-content: center;
      margin-top: 0.15rem;
    }}
    .chip {{
      font-size: 0.65rem;
      font-weight: 650;
      padding: 0.2rem 0.45rem;
      border-radius: 6px;
      background: rgba(0, 0, 0, 0.05);
      color: var(--card-muted);
      font-variant-numeric: tabular-nums;
    }}
    .chip b {{
      color: var(--card-fg);
      font-weight: 700;
      margin-left: 0.15em;
    }}
    .class-saved {{
      margin-top: auto;
      padding-top: 0.65rem;
      border-top: 1px solid rgba(0, 0, 0, 0.08);
      text-align: center;
      color: var(--card-muted);
      line-height: 1.35;
    }}
    .class-saved-h {{
      font-size: 0.6rem;
      font-weight: 750;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      margin-bottom: 0.25rem;
      color: #7a8290;
    }}
    .class-saved-class {{
      font-size: 0.72rem;
      font-weight: 700;
      color: #1a4a7a;
      text-align: center;
      word-break: break-word;
      margin-bottom: 0.2rem;
      line-height: 1.25;
    }}
    .class-saved-class[hidden] {{
      display: none !important;
    }}
    .class-saved-when {{
      font-size: 0.72rem;
      font-weight: 500;
      word-break: break-word;
      margin-bottom: 0.35rem;
      color: var(--card-fg);
    }}
    .class-saved-nums {{ display: none; }}
    .debug {{
      max-width: 100%;
      font-size: 0.72rem;
      color: var(--muted);
      text-align: left;
      line-height: 1.5;
      padding: 0.75rem 1rem;
      border-radius: var(--radius-md);
      background: rgba(0, 0, 0, 0.2);
      border: 1px solid var(--stroke);
    }}
    .debug code {{
      font-size: 0.68rem;
      color: #b8c0d0;
    }}
    .user-classes-cards {{
      display: flex;
      flex-wrap: wrap;
      gap: 1rem;
      align-items: stretch;
      align-content: flex-start;
    }}
    .user-classes-placeholder {{
      font-size: 0.84rem;
      color: var(--muted);
      padding: 0.75rem 0;
      max-width: 18rem;
      line-height: 1.45;
    }}
    .card-user-class .card-title {{
      word-break: break-word;
      white-space: normal;
      line-height: 1.2;
      font-size: 0.75rem;
      letter-spacing: 0.06em;
    }}
    .card.card-user-class {{
      height: auto;
      min-height: 12rem;
    }}
    .card-user-class .card-rows {{
      flex: 0 0 auto;
      display: flex;
      flex-direction: column;
      gap: 0.2rem;
    }}
    .card-user-class .row-user-time {{
      font-size: 0.72rem;
      white-space: normal;
      word-break: break-word;
      line-height: 1.3;
      text-align: center;
      color: var(--card-muted);
      font-weight: 500;
    }}
    .card-user-class .card-user-metrics {{
      flex: 0 0 auto;
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 0.35rem;
      margin-top: 0.35rem;
      padding-top: 0.5rem;
      border-top: 1px solid rgba(0, 0, 0, 0.07);
    }}
    .card-user-class .row-user-metric {{
      font-size: 0.62rem;
      font-weight: 650;
      text-align: center;
      line-height: 1.25;
      white-space: normal;
      word-break: break-word;
      padding: 0.35rem 0.2rem;
      border-radius: 8px;
      background: rgba(255, 255, 255, 0.55);
      color: var(--card-muted);
    }}
    .card-user-class .class-user-saved {{
      flex: 0 0 auto;
      margin-top: 0.35rem;
      padding-top: 0.5rem;
      border-top: 1px solid rgba(0, 0, 0, 0.08);
      text-align: center;
      color: var(--card-muted);
      line-height: 1.25;
    }}
    .card-user-class .class-user-saved .class-saved-h {{
      font-size: 0.58rem;
      font-weight: 750;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      margin-bottom: 0.2rem;
    }}
    .card-user-class .class-user-saved .class-saved-when {{
      font-size: 0.65rem;
      word-break: break-word;
      margin-bottom: 0.3rem;
      color: var(--card-fg);
    }}
    .card-user-class .class-user-saved .class-saved-nums {{
      font-size: 0.65rem;
      font-weight: 650;
      white-space: normal;
    }}
    .card-user-class .card-user-actions {{
      margin-top: 0.5rem;
      text-align: center;
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
      justify-content: center;
      align-items: center;
    }}
    .btn-del-class {{
      padding: 0.28rem 0.55rem;
      font-size: 0.72rem;
      border-radius: 999px;
      border: 1px solid rgba(200, 80, 70, 0.35);
      background: rgba(255, 255, 255, 0.5);
      color: #b45348;
      cursor: pointer;
      font-family: inherit;
      font-weight: 600;
    }}
    .btn-del-class:hover {{ background: rgba(245, 155, 139, 0.15); }}
    .card-user-class .btn-start-class {{
      display: inline-flex;
      align-items: center;
      padding: 0.3rem 0.65rem;
      font-size: 0.72rem;
      font-weight: 650;
      border-radius: 999px;
      text-decoration: none;
      color: #0a0c10;
      background: linear-gradient(135deg, #9ec5fe 0%, #6ea8fe 100%);
      border: 1px solid rgba(0, 0, 0, 0.08);
      font-family: inherit;
      cursor: pointer;
    }}
    .card-user-class .btn-start-class:hover {{ filter: brightness(1.05); }}
    .card-user-class .btn-start-class.disabled {{
      pointer-events: none;
      opacity: 0.45;
      cursor: not-allowed;
    }}
    @keyframes live-ring {{
      0%, 100% {{
        box-shadow:
          var(--shadow-card),
          0 0 0 2px rgba(46, 204, 113, 0.45),
          0 0 14px rgba(46, 204, 113, 0.2);
      }}
      50% {{
        box-shadow:
          var(--shadow-card),
          0 0 0 4px rgba(46, 204, 113, 0.85),
          0 0 22px rgba(46, 204, 113, 0.45);
      }}
    }}
    .card.card-user-class.card-user-class-live {{
      position: relative;
      animation: live-ring 1.4s ease-in-out infinite;
    }}
    .card.card-user-class.card-user-class-live .card-title {{
      color: #1a6b3d;
    }}
    .card.card-class.card-session-live {{
      animation: live-ring 1.4s ease-in-out infinite;
    }}
    .card.card-class.card-session-live .card-title {{
      color: #1a6b3d;
    }}
    .class-live-pill {{
      display: inline-block;
      margin-left: 0.35rem;
      padding: 0.12rem 0.38rem;
      font-size: 0.55rem;
      font-weight: 800;
      letter-spacing: 0.12em;
      vertical-align: middle;
      border-radius: 999px;
      color: #0d3d22;
      background: linear-gradient(135deg, #7bed9f 0%, #2ecc71 100%);
      box-shadow: 0 0 8px rgba(46, 204, 113, 0.45);
    }}
    @media (prefers-reduced-motion: reduce) {{
      .card.card-user-class.card-user-class-live,
      .card.card-class.card-session-live {{
        animation: none;
        box-shadow:
          var(--shadow-card),
          0 0 0 3px rgba(46, 204, 113, 0.75);
      }}
      .class-live-pill {{ animation: none; }}
    }}
    @media (max-width: 520px) {{
      .stat-grid {{ grid-template-columns: 1fr 1fr; }}
      .card-class .stat-grid-live {{ grid-template-columns: 1fr 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="page">
  <header class="page-header">
    <div>
      <h1>Class attendance</h1>
      <p class="sub">Room totals from the camera · live session deltas · last saved row when a class ends.</p>
    </div>
    <div class="attendance-tools">
      <button type="button" class="att-tool" id="btn-att-start">Start class</button>
      <button type="button" class="att-tool end" id="btn-att-end">End class</button>
    </div>
  </header>
  <p class="schedule-clock-banner" id="schedule-clock-banner">Times on class cards use this clock: <strong id="schedule-clock-text">{html.escape(schedule.clock_label())}</strong></p>
  <p id="camera-stale-warn" class="camera-stale-warn" hidden></p>
  <p id="schedule-auto-hint" class="schedule-hint" hidden></p>
  <section class="class-builder" aria-label="Create a scheduled class">
    <h2>Your class cards</h2>
    <p class="hint">While <code>start ≤ now &lt; end</code> on this clock, counting can <strong>start by itself</strong> once per window; at <strong>end</strong> it stops and saves. Use <strong>Start now</strong> on a card to begin that class <em>immediately</em> (still ends at that card&rsquo;s end time). Use top <strong>Start class</strong> for a session <em>not</em> tied to a card (press End yourself). Set zone <code>GV_RECEIVER_SCHEDULE_TZ</code> on the service if this machine is not in your gym&rsquo;s timezone.</p>
    <div class="class-builder-row">
      <input type="text" id="new-class-name" maxlength="200" placeholder="Class name (e.g. Math 7A)" autocomplete="off"/>
      <button type="button" id="btn-add-class">Add class card</button>
      <button type="button" id="btn-clear-all-classes" class="btn-clear-all">Remove all</button>
    </div>
    <div class="class-builder-row class-builder-row-dates">
      <span class="class-date-label">Start</span>
      <input type="datetime-local" id="new-class-time" title="Class start time"/>
      <span class="class-date-arrow" aria-hidden="true">→</span>
      <span class="class-date-label">End</span>
      <input type="datetime-local" id="new-class-end-time" title="Class end time"/>
    </div>
  </section>
  <div class="cards-row">
    <div class="card card-room" aria-label="Room people counter">
      <div class="card-title">Room</div>
      <div class="stat-grid" aria-label="Cumulative camera totals">
        <div class="stat"><span class="stat-n" id="room-entry">{cell(st["entry"])}</span><span class="stat-l">Entry</span></div>
        <div class="stat"><span class="stat-n" id="room-exit">{cell(st["exit"])}</span><span class="stat-l">Exit</span></div>
        <div class="stat"><span class="stat-n" id="room-stay">{cell(st["stay"])}</span><span class="stat-l">Stay</span></div>
      </div>
    </div>
    <div class="class-stack">
      <div class="card card-class" id="live-session-card" aria-label="Live camera attendance and last saved">
        <div class="card-title" id="live-session-title">Live session</div>
        <div class="stat-grid stat-grid-live" aria-label="This class session">
          <div class="stat"><span class="stat-n" id="class-present">{pr}</span><span class="stat-l">Present</span></div>
          <div class="stat"><span class="stat-n" id="class-arrived">{arr}</span><span class="stat-l">Arrived</span></div>
          <div class="stat"><span class="stat-n" id="class-departed">{dep}</span><span class="stat-l">Departed</span></div>
          <div class="stat"><span class="stat-n" id="class-attended">{arr}</span><span class="stat-l">Attended</span></div>
        </div>
        <div class="class-saved">
          <div class="class-saved-h">Last saved</div>
          <div class="class-saved-class" id="saved-class-name"{saved_cls_hidden}>{saved_cn}</div>
          <div class="class-saved-when" id="saved-when">{saved_when}</div>
          <div class="saved-chips" aria-label="Last saved totals">
            <span class="chip">Present<b id="saved-p">{saved_p}</b></span>
            <span class="chip">Arrived<b id="saved-a">{saved_a}</b></span>
            <span class="chip">Departed<b id="saved-d">{saved_d}</b></span>
            <span class="chip">Attended<b id="saved-att">{saved_att}</b></span>
          </div>
        </div>
      </div>
    </div>
    <div id="user-classes-cards" class="user-classes-cards" aria-live="polite"></div>
  </div>
  {dbg}
  </div>
<script>
(function () {{
  var pollMs = 1000;
  function classApiHeaders() {{
    var h = {{ "Content-Type": "application/json" }};
    var m = document.querySelector('meta[name="gv-receiver-mutation-token"]');
    if (m && m.getAttribute("content")) {{
      h["X-GV-Receiver-Mutation-Token"] = m.getAttribute("content");
    }}
    return h;
  }}
  function postAttendance(action, classId) {{
    var body = {{ action: action }};
    if (classId) body.class_id = classId;
    fetch("/api/attendance", {{
      method: "POST",
      headers: classApiHeaders(),
      body: JSON.stringify(body),
    }})
      .then(function (r) {{
        return r.json().then(function (j) {{
          if (!r.ok) {{
            if (j && j.error === "forbidden")
              window.alert("Not authorized to change attendance.");
            return;
          }}
          if (j && j.ok) tick();
        }});
      }})
      .catch(function () {{
        window.alert("Attendance request failed.");
      }});
  }}
  function sym(v) {{ return v === null || v === undefined ? "—" : String(v); }}
  function setTotals(prefix, t) {{
    var e = document.getElementById(prefix + "-entry");
    var x = document.getElementById(prefix + "-exit");
    var s = document.getElementById(prefix + "-stay");
    if (e) e.textContent = sym(t.entry);
    if (x) x.textContent = sym(t.exit);
    if (s) s.textContent = sym(t.stay);
  }}
  function setClass(c) {{
    var a = document.getElementById("class-present");
    var b = document.getElementById("class-arrived");
    var d = document.getElementById("class-departed");
    var t = document.getElementById("class-attended");
    if (a) a.textContent = c.present;
    if (b) b.textContent = c.arrived;
    if (d) d.textContent = c.departed;
    if (t) {{
      t.textContent =
        c.arrived != null && c.arrived !== undefined ? String(c.arrived) : "—";
    }}
  }}
  function _savedRowMatchesCard(row, cardId, cardName) {{
    if (!row) return false;
    if (row.class_id != null && row.class_id !== undefined && cardId) {{
      if (String(row.class_id) === String(cardId)) return true;
    }}
    var sn = (row.class_name && String(row.class_name).trim()) || "";
    var cn = (cardName && String(cardName).trim()) || "";
    if (sn && cn && sn === cn) return true;
    return false;
  }}
  function _firstSavedForCard(savedRows, cardId, cardName) {{
    if (!savedRows || !savedRows.length) return null;
    for (var i = 0; i < savedRows.length; i++) {{
      if (_savedRowMatchesCard(savedRows[i], cardId, cardName)) return savedRows[i];
    }}
    return null;
  }}
  function appendUserCardLiveSaved(
    card,
    classStats,
    savedRows,
    sessionActive,
    session,
    cardId,
    cardName
  ) {{
    var sid =
      session && session.class_id != null && session.class_id !== undefined
        ? String(session.class_id)
        : "";
    var liveThis =
      !!(sessionActive && sid && cardId && String(cardId) === sid);
    var rowForCard = _firstSavedForCard(savedRows, cardId, cardName);
    var savedThis = !!rowForCard;
    var cs = classStats || {{}};
    var met = document.createElement("div");
    met.className = "card-user-metrics";
    [["Present", "present"], ["Arrived", "arrived"], ["Departed", "departed"]].forEach(function (pair) {{
      var row = document.createElement("div");
      row.className = "row row-user-metric";
      var v;
      if (liveThis) {{
        v = cs[pair[1]];
      }} else if (savedThis && rowForCard) {{
        v = rowForCard[pair[1]];
      }} else {{
        v = undefined;
      }}
      row.textContent =
        pair[0] + ": " + (v != null && v !== undefined ? String(v) : "—");
      met.appendChild(row);
    }});
    card.appendChild(met);
    var sv = document.createElement("div");
    sv.className = "class-user-saved";
    var h = document.createElement("div");
    h.className = "class-saved-h";
    h.textContent = liveThis ? "This class (live)" : "Last saved (this class)";
    sv.appendChild(h);
    var when = document.createElement("div");
    when.className = "class-saved-when";
    var nums = document.createElement("div");
    nums.className = "class-saved-nums";
    if (liveThis) {{
      when.textContent = "Session running — numbers update with the camera.";
      nums.textContent = "End class to write a saved row.";
    }} else if (!rowForCard || !savedThis) {{
      when.textContent = "—";
      nums.textContent =
        "No saved snapshot for this card yet (or latest save is another class).";
    }} else {{
      when.textContent = rowForCard.ended_at ? String(rowForCard.ended_at) : "—";
      var p = rowForCard.present != null ? String(rowForCard.present) : "—";
      var a = rowForCard.arrived != null ? String(rowForCard.arrived) : "—";
      var d = rowForCard.departed != null ? String(rowForCard.departed) : "—";
      var att =
        rowForCard.attended != null
          ? String(rowForCard.attended)
          : rowForCard.arrived != null
            ? String(rowForCard.arrived)
            : "—";
      nums.textContent = "P " + p + " · A " + a + " · D " + d + " · Attended " + att;
    }}
    sv.appendChild(when);
    sv.appendChild(nums);
    card.appendChild(sv);
  }}
  function renderUserClassCards(classes, sessionActive, classStats, savedRows, session) {{
    var wrap = document.getElementById("user-classes-cards");
    if (!wrap) return;
    wrap.textContent = "";
    if (!classes || !classes.length) {{
      var ph = document.createElement("div");
      ph.className = "user-classes-placeholder";
      ph.textContent = "No class cards yet — use Add class card above.";
      wrap.appendChild(ph);
      return;
    }}
    var sid =
      session && session.class_id != null && session.class_id !== undefined
        ? String(session.class_id)
        : "";
    classes.slice().reverse().forEach(function (c) {{
      var card = document.createElement("div");
      card.className = "card card-user-class";
      card.setAttribute("aria-label", "Class: " + (c.name || ""));
      var idv = c.id || "";
      if (sessionActive && sid && idv && sid === String(idv)) {{
        card.classList.add("card-user-class-live");
      }}
      var ttl = document.createElement("div");
      ttl.className = "card-title";
      ttl.appendChild(document.createTextNode(c.name || "Class"));
      if (sessionActive && sid && idv && sid === String(idv)) {{
        ttl.appendChild(document.createTextNode(" "));
        var pill = document.createElement("span");
        pill.className = "class-live-pill";
        pill.textContent = "LIVE";
        ttl.appendChild(pill);
      }}
      var rows = document.createElement("div");
      rows.className = "card-rows";
      var r1 = document.createElement("div");
      r1.className = "row row-user-time";
      r1.textContent = "Starts: " + (c.start_time || "—");
      rows.appendChild(r1);
      var r2 = document.createElement("div");
      r2.className = "row row-user-time";
      r2.textContent = "Ends: " + (c.end_time || "—");
      rows.appendChild(r2);
      var act = document.createElement("div");
      act.className = "card-user-actions";
      if (!sessionActive && idv) {{
        var sta = document.createElement("button");
        sta.type = "button";
        sta.className = "btn-start-class";
        sta.setAttribute("data-class-id", idv);
        sta.textContent = "Start now";
        act.appendChild(sta);
      }} else if (sessionActive && idv) {{
        var stx = document.createElement("span");
        stx.className = "btn-start-class disabled";
        stx.textContent = "Start now";
        stx.title = "A live session is already running — End class first.";
        act.appendChild(stx);
      }}
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-del-class";
      btn.textContent = "Remove";
      btn.setAttribute("data-id", idv);
      act.appendChild(btn);
      card.appendChild(ttl);
      card.appendChild(rows);
      appendUserCardLiveSaved(
        card,
        classStats,
        savedRows,
        sessionActive,
        session,
        idv,
        c.name || ""
      );
      card.appendChild(act);
      wrap.appendChild(card);
    }});
  }}
  function setDebug(dbg) {{
    var p = document.getElementById("dbg-post");
    var r = document.getElementById("dbg-parse");
    if (!p || !r) return;
    if (!dbg || !dbg.last_post) {{
      p.textContent = "Last POST: —";
      r.textContent = "Parse: —";
      return;
    }}
    p.textContent = "Last POST: " + dbg.last_post + " · " + dbg.last_len + " bytes";
    r.textContent = "Parse: " + (dbg.last_parse || "—");
  }}
  function setSavedCard(rows) {{
    var w = document.getElementById("saved-when");
    var p = document.getElementById("saved-p");
    var a = document.getElementById("saved-a");
    var d = document.getElementById("saved-d");
    var t = document.getElementById("saved-att");
    if (!w || !p || !a || !d) return;
    if (!rows || !rows.length) {{
      w.textContent = "End class to keep last results here.";
      p.textContent = a.textContent = d.textContent = "—";
      if (t) t.textContent = "—";
      var cn = document.getElementById("saved-class-name");
      if (cn) {{ cn.textContent = ""; cn.hidden = true; }}
      return;
    }}
    var r = rows[0];
    w.textContent = r.ended_at ? String(r.ended_at) : "—";
    p.textContent = r.present != null ? String(r.present) : "—";
    a.textContent = r.arrived != null ? String(r.arrived) : "—";
    d.textContent = r.departed != null ? String(r.departed) : "—";
    if (t) {{
      var att = r.attended != null ? r.attended : r.arrived;
      t.textContent = att != null ? String(att) : "—";
    }}
    var cn2 = document.getElementById("saved-class-name");
    if (cn2) {{
      var nm = r.class_name ? String(r.class_name).trim() : "";
      if (nm) {{
        cn2.textContent = nm;
        cn2.hidden = false;
      }} else {{
        cn2.textContent = "";
        cn2.hidden = true;
      }}
    }}
  }}
  function tick() {{
    fetch("/api/poll", {{ cache: "no-store" }})
      .then(function (res) {{ return res.ok ? res.json() : null; }})
      .then(function (j) {{
        if (!j) return;
        var sc = document.getElementById("schedule-clock-text");
        if (sc && j.schedule && j.schedule.now && j.schedule.tz) {{
          sc.textContent = j.schedule.now + " (" + j.schedule.tz + ")";
        }}
        var cw = document.getElementById("camera-stale-warn");
        if (cw) {{
          if (j.camera && j.camera.stale) {{
            var host = (window.location && window.location.host) || "this-server:8765";
            var age = j.camera.age_seconds;
            var ageStr =
              age != null && age !== undefined
                ? "Last camera POST was about " + Math.floor(age / 60) + " min ago."
                : "No camera POST has been recorded yet.";
            cw.hidden = false;
            cw.textContent =
              ageStr +
              " Numbers on this page can lag behind the camera. Check the device HTTP notification URL (must hit http://" +
              host +
              "/SendAlarmData) and firewall. Receiver bind: see GV_RECEIVER_LISTEN on the service.";
          }} else {{
            cw.hidden = true;
            cw.textContent = "";
          }}
        }}
        var t = {{ entry: j.entry, exit: j.exit, stay: j.stay }};
        setTotals("room", t);
        setClass(j.class || {{}});
        (function (sess) {{
          var el = document.getElementById("schedule-auto-hint");
          if (!el) return;
          if (sess && sess.active && sess.auto_schedule) {{
            el.hidden = false;
            el.textContent =
              "This live session started automatically when the clock entered your class card window. It will end at that card end time (server clock).";
          }} else if (sess && sess.active && sess.linked_to_class) {{
            el.hidden = false;
            el.textContent =
              "This live session was started with Start now on a class card. It will still end at that card end time (server clock), or press End class.";
          }} else {{
            el.hidden = true;
            el.textContent = "";
          }}
        }})(j.session || {{}});
        setDebug(j.debug || {{}});
        setSavedCard(j.attendance_saved || []);
        var lc = document.getElementById("live-session-card");
        var lt = document.getElementById("live-session-title");
        if (lc) {{
          var linked =
            j.session &&
            j.session.active &&
            j.session.class_id != null &&
            j.session.class_id !== undefined &&
            String(j.session.class_id).length > 0;
          lc.classList.toggle("card-session-live", !!(j.session && j.session.active && !linked));
        }}
        if (lt) {{
          var linked2 =
            j.session &&
            j.session.active &&
            j.session.class_id != null &&
            j.session.class_id !== undefined &&
            String(j.session.class_id).length > 0;
          if (j.session && j.session.active && !linked2) {{
            lt.textContent = "";
            lt.appendChild(document.createTextNode("Live session "));
            var lp = document.createElement("span");
            lp.className = "class-live-pill";
            lp.textContent = "LIVE";
            lt.appendChild(lp);
          }} else {{
            lt.textContent = "Live session";
          }}
        }}
        renderUserClassCards(
          j.classes || [],
          !!(j.session && j.session.active),
          j.class || {{}},
          j.attendance_saved || [],
          j.session || {{}}
        );
      }})
      .catch(function () {{}});
  }}
  var ucWrap = document.getElementById("user-classes-cards");
  if (ucWrap) {{
    ucWrap.addEventListener("click", function (ev) {{
      var t = ev.target;
      if (!t || !t.classList) return;
      if (t.classList.contains("btn-start-class") && !t.classList.contains("disabled")) {{
        var cid = t.getAttribute("data-class-id");
        if (cid) postAttendance("start", cid);
        return;
      }}
      if (!t.classList.contains("btn-del-class")) return;
      var id = t.getAttribute("data-id");
      if (!id) return;
      fetch("/api/class", {{
        method: "POST",
        headers: classApiHeaders(),
        body: JSON.stringify({{ action: "delete", id: id }}),
      }})
        .then(function (r) {{
          return r.json().then(function (j) {{
            if (!r.ok) {{
              if (j && j.error === "forbidden")
                window.alert("Not authorized to change class data.");
              return;
            }}
            if (j && j.ok) tick();
          }});
        }});
    }});
  }}
  var btnAdd = document.getElementById("btn-add-class");
  if (btnAdd) {{
    btnAdd.addEventListener("click", function () {{
      var n = document.getElementById("new-class-name");
      var tm = document.getElementById("new-class-time");
      var tmEnd = document.getElementById("new-class-end-time");
      if (!n || !tm || !tmEnd) return;
      var name = (n.value || "").trim();
      var time = (tm.value || "").trim();
      var timeEnd = (tmEnd.value || "").trim();
      if (!name || !time || !timeEnd) {{
        window.alert("Please enter class name, start time, and end time.");
        return;
      }}
      if (time >= timeEnd) {{
        window.alert("End time must be after start time.");
        return;
      }}
      fetch("/api/class", {{
        method: "POST",
        headers: classApiHeaders(),
        body: JSON.stringify({{
          action: "create",
          name: name,
          start_time: time,
          end_time: timeEnd,
        }}),
      }})
        .then(function (r) {{
          return r.json().then(function (j) {{
            if (!r.ok) {{
              if (j && j.error === "forbidden")
                window.alert("Not authorized to change class data.");
              return;
            }}
            if (j && j.ok) {{
              n.value = "";
              tm.value = "";
              tmEnd.value = "";
              tick();
            }} else {{
              var err = (j && j.error) || "Could not save class.";
              if (err === "end_must_be_after_start")
                err = "End time must be after start time.";
              if (err === "name_start_and_end_required")
                err = "Name, start, and end are required.";
              window.alert(err);
            }}
          }});
        }})
        .catch(function () {{ window.alert("Could not save class."); }});
    }});
  }}
  var btnClrAll = document.getElementById("btn-clear-all-classes");
  if (btnClrAll) {{
    btnClrAll.addEventListener("click", function () {{
      if (!window.confirm("Remove every saved class card? This cannot be undone.")) return;
      fetch("/api/class", {{
        method: "POST",
        headers: classApiHeaders(),
        body: JSON.stringify({{ action: "clear_all" }}),
      }})
        .then(function (r) {{
          return r.json().then(function (j) {{
            if (!r.ok) {{
              if (j && j.error === "forbidden")
                window.alert("Not authorized to change class data.");
              return;
            }}
            if (j && j.ok) tick();
            else window.alert((j && j.error) || "Could not clear.");
          }});
        }})
        .catch(function () {{ window.alert("Could not clear."); }});
    }});
  }}
  var btnAttStart = document.getElementById("btn-att-start");
  var btnAttEnd = document.getElementById("btn-att-end");
  if (btnAttStart) btnAttStart.addEventListener("click", function () {{ postAttendance("start", ""); }});
  if (btnAttEnd) btnAttEnd.addEventListener("click", function () {{ postAttendance("end", ""); }});
  setInterval(tick, pollMs);
  tick();
}})();
</script>
</body>
</html>
"""
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        pu = urlparse(self.path)
        if pu.path == api.ROUTE_V1_ADMIN_USERS or pu.path.startswith(
            api.ROUTE_V1_ADMIN_USERS + "/"
        ):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > config.MAX_CLASS_POST_BYTES:
                self.send_error(413)
                return
            raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
            payload = api.parse_json_object(raw)
            if payload is None:
                self._send_json(api.v1_error(code="bad_json"))
                return
            out = api.dispatch_v1_admin_users(
                "POST", pu.path, self.headers.get("Authorization"), payload
            )
            assert out is not None
            body, status = out
            self._send_json(body, status=status)
            return
        if pu.path == api.ROUTE_V1_AUTH_REFRESH:
            self._handle_v1_auth_refresh_post()
            return
        if pu.path == api.ROUTE_V1_AUTH_LOGOUT:
            self._handle_v1_auth_logout_post()
            return
        if pu.path == api.ROUTE_V1_AUTH_CHANGE_PASSWORD:
            self._handle_v1_auth_change_password_post()
            return
        if pu.path == api.ROUTE_V1_AUTH_LOGIN:
            self._handle_v1_auth_login_post()
            return
        if pu.path == api.ROUTE_V1_ATTENDANCE:
            self._handle_v1_attendance_post()
            return
        if pu.path == api.ROUTE_V1_CLASS:
            self._handle_v1_class_post()
            return
        if pu.path == api.ROUTE_ATTENDANCE:
            self._handle_attendance_post()
            return
        if pu.path == api.ROUTE_CLASS:
            self._handle_class_post()
            return
        if pu.path != "/SendAlarmData" and not pu.path.startswith("/SendAlarmData?"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_ALARM_POST_BYTES:
            self.send_error(413)
            return
        body = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        smart = parse_gv.smart_label(body)
        ok, reason = _parse_counts(body)

        st = _load()
        st["last_post"] = now
        st["last_len"] = len(body)
        st["last_smart"] = smart
        st["last_parse"] = "OK " + reason if ok else "NO_MATCH " + reason
        _save(st)

        snippet = body[:3500].replace("\r", " ").replace("\n", " ")
        _append_log(
            f"{now} len={len(body)} smart={smart} parsed={'yes' if ok else 'no'} {reason} :: {snippet}"
        )

        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")


def main():
    _save(_load())
    state_store.touch_attendance_log()
    # post.log is only written on POST; create it at startup so `tail -f` works.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    _append_log(f"{now} len=0 smart=- parsed=no listener_started :: (no body)")
    httpd = HTTPServer((LISTEN, PORT), Handler)
    Thread(target=_scheduler_loop, daemon=True).start()
    print("GeoVision receiver on http://%s:%s/" % (LISTEN, PORT))
    httpd.serve_forever()


if __name__ == "__main__":
    main()
