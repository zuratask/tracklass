"""HTTP routing and dashboard HTML assembly (stdlib only)."""
from __future__ import annotations

import html
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import api
import auth_service
import config
import parse_gv
import schedule

_REPO = Path(__file__).resolve().parent
_TEMPLATE_PATH = _REPO / "templates" / "dashboard.html"
_LOGIN_TEMPLATE_PATH = _REPO / "templates" / "login.html"
_APP_SHELL_TEMPLATE_PATH = _REPO / "templates" / "app_shell.html"
_STATIC_JS_PATH = _REPO / "static" / "dashboard.js"
_STATIC_AUTH_UI_PATH = _REPO / "static" / "auth_ui.js"
_STATIC_APP_ADMIN_PATH = _REPO / "static" / "app_admin.js"
_STATIC_APP_OPS_PATH = _REPO / "static" / "app_ops.js"
_STATIC_ACCOUNT_PASSWORD_PATH = _REPO / "static" / "account_password.js"

_dashboard_template_cache: str | None = None
_login_template_cache: str | None = None
_app_shell_template_cache: str | None = None
_dashboard_js_cache: bytes | None = None
_auth_ui_js_cache: bytes | None = None
_app_admin_js_cache: bytes | None = None
_app_ops_js_cache: bytes | None = None
_account_password_js_cache: bytes | None = None


def _dashboard_template() -> str:
    global _dashboard_template_cache
    if _dashboard_template_cache is None:
        _dashboard_template_cache = _TEMPLATE_PATH.read_text(encoding="utf-8")
    return _dashboard_template_cache


def _dashboard_js_bytes() -> bytes:
    global _dashboard_js_cache
    if _dashboard_js_cache is None:
        _dashboard_js_cache = _STATIC_JS_PATH.read_bytes()
    return _dashboard_js_cache


def _login_template() -> str:
    global _login_template_cache
    if _login_template_cache is None:
        _login_template_cache = _LOGIN_TEMPLATE_PATH.read_text(encoding="utf-8")
    return _login_template_cache


def _app_shell_template() -> str:
    global _app_shell_template_cache
    if _app_shell_template_cache is None:
        _app_shell_template_cache = _APP_SHELL_TEMPLATE_PATH.read_text(encoding="utf-8")
    return _app_shell_template_cache


def render_app_shell_html() -> str:
    """Serve /app HTML with optional mutation-token meta for v1 class/attendance POSTs."""
    tpl = _app_shell_template()
    if config.mutation_token_required():
        mutation_meta = (
            '<meta name="gv-receiver-mutation-token" content="'
            + html.escape(config.MUTATION_TOKEN, quote=True)
            + '"/>'
        )
    else:
        mutation_meta = ""
    return tpl.replace("__MUTATION_TOKEN_META__", mutation_meta)


def _auth_ui_js_bytes() -> bytes:
    global _auth_ui_js_cache
    if _auth_ui_js_cache is None:
        _auth_ui_js_cache = _STATIC_AUTH_UI_PATH.read_bytes()
    return _auth_ui_js_cache


def _app_admin_js_bytes() -> bytes:
    global _app_admin_js_cache
    if _app_admin_js_cache is None:
        _app_admin_js_cache = _STATIC_APP_ADMIN_PATH.read_bytes()
    return _app_admin_js_cache


def _app_ops_js_bytes() -> bytes:
    global _app_ops_js_cache
    if _app_ops_js_cache is None:
        _app_ops_js_cache = _STATIC_APP_OPS_PATH.read_bytes()
    return _app_ops_js_cache


def _account_password_js_bytes() -> bytes:
    global _account_password_js_cache
    if _account_password_js_cache is None:
        _account_password_js_cache = _STATIC_ACCOUNT_PASSWORD_PATH.read_bytes()
    return _account_password_js_cache


def render_dashboard_html(st: dict) -> str:
    """Fill templates/dashboard.html placeholders from server state."""
    import app as app_mod

    def cell(v):
        s = str(v) if v is not None else "—"
        return html.escape(s)

    pr, arr, dep = app_mod._class_attendance_display(st)
    pr, arr, dep = html.escape(pr), html.escape(arr), html.escape(dep)

    lp = html.escape(str(st["last_post"])) if st.get("last_post") else ""
    ll = int(st.get("last_len", 0) or 0)
    par = html.escape(str(st.get("last_parse", "—"))) if st.get("last_post") else "—"
    dbg = f"""<div class="debug" id="debug-block">
  <span id="dbg-post">Last POST: {lp or "—"} &middot; {ll} bytes</span><br/>
  <span id="dbg-parse">Parse: {par}</span><br/>
  <code>tail -f {html.escape(config.POST_LOG_PATH)}</code>
</div>"""

    hist1 = app_mod._read_attendance_history(1)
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

    tpl = _dashboard_template()
    if config.mutation_token_required():
        mutation_meta = (
            '<meta name="gv-receiver-mutation-token" content="'
            + html.escape(config.MUTATION_TOKEN, quote=True)
            + '"/>'
        )
    else:
        mutation_meta = ""

    subs = {
        "MUTATION_TOKEN_META": mutation_meta,
        "SCHEDULE_CLOCK": html.escape(schedule.clock_label()),
        "ROOM_ENTRY": cell(st["entry"]),
        "ROOM_EXIT": cell(st["exit"]),
        "ROOM_STAY": cell(st["stay"]),
        "CLASS_PR": pr,
        "CLASS_ARR": arr,
        "CLASS_DEP": dep,
        "SAVED_CLASS_HIDDEN_ATTR": saved_cls_hidden,
        "SAVED_CLASS_NAME": saved_cn,
        "SAVED_WHEN": saved_when,
        "SAVED_P": saved_p,
        "SAVED_A": saved_a,
        "SAVED_D": saved_d,
        "SAVED_ATT": saved_att,
        "DEBUG_BLOCK": dbg,
    }
    out = tpl
    for k, v in subs.items():
        out = out.replace(f"__{k}__", v)
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.address_string(), fmt % args))

    def _send_json(self, obj: dict, status: int = 200) -> None:
        raw = api.dumps_json(obj)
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
        import app as app_mod

        pu = urlparse(self.path)
        if pu.path == api.ROUTE_POLL:
            self._send_json(api.get_poll_state())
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
            raw = _auth_ui_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/app_admin.js":
            raw = _app_admin_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/app_ops.js":
            raw = _app_ops_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/account_password.js":
            raw = _account_password_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/static/dashboard.js":
            raw = _dashboard_js_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/login":
            raw = _login_template().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if pu.path == "/app":
            raw = render_app_shell_html().encode("utf-8")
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
                cur0 = app_mod._load()
                att0 = cur0.get("attendance") or {}
                if not att0.get("active"):
                    cid_q = (qs.get("class_id") or [None])[0]
                    if cid_q and app_mod._class_id_exists(cur0, cid_q.strip()):
                        app_mod._attendance_start(cid_q.strip())
                    else:
                        app_mod._attendance_start()
            elif act == "end":
                app_mod._attendance_end()
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        st = app_mod._load()
        body = render_dashboard_html(st)
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        import app as app_mod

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
        if not api.is_send_alarm_path(pu.path):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > config.MAX_ALARM_POST_BYTES:
            self.send_error(413)
            return
        body = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        smart = parse_gv.smart_label(body)
        ok, reason = app_mod._parse_counts(body)

        st = app_mod._load()
        st["last_post"] = now
        st["last_len"] = len(body)
        st["last_smart"] = smart
        st["last_parse"] = "OK " + reason if ok else "NO_MATCH " + reason
        app_mod._save(st)

        snippet = body[:3500].replace("\r", " ").replace("\n", " ")
        app_mod._append_log(
            f"{now} len={len(body)} smart={smart} parsed={'yes' if ok else 'no'} {reason} :: {snippet}"
        )

        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")
