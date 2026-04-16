"""Audit log table and API (auth SQLite)."""

from __future__ import annotations

import sqlite3

import api
import audit_log
import auth_service
import config


def test_audit_v1_class_create_records_action(monkeypatch):
    calls = []

    def capture(**kw):
        calls.append(kw)

    monkeypatch.setattr("audit_log.record", capture)
    audit_log.audit_v1_class(
        {"id": 2, "email": "ins@x.org"},
        {"action": "create", "name": "HIIT", "start_time": "a", "end_time": "b"},
        {"ok": True, "classes": [{"id": "deadbeef", "name": "HIIT"}]},
    )
    assert len(calls) == 1
    assert calls[0]["action"] == "class_created"
    assert calls[0]["target_type"] == "class"
    assert calls[0]["target_id"] == "deadbeef"


def test_login_writes_audit_row(tmp_path, monkeypatch):
    db = str(tmp_path / "aud.db")
    monkeypatch.setattr(config, "AUTH_DB_PATH", db)
    auth_service.create_user("u@x.org", "password-ok-8", role="instructor")
    body, st = api.post_v1_auth_login({"email": "u@x.org", "password": "password-ok-8"})
    assert st == 200
    assert body["ok"] is True
    conn = sqlite3.connect(db)
    try:
        n = conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action = 'login'"
        ).fetchone()[0]
        assert int(n) >= 1
    finally:
        conn.close()


def test_admin_audit_requires_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "a2.db"))
    auth_service.create_user("a@x.org", "pw", role="admin")
    auth_service.create_user("i@x.org", "pw", role="instructor")
    ad_tok = api.post_v1_auth_login({"email": "a@x.org", "password": "pw"})[0]["data"][
        "access_token"
    ]
    ins_tok = api.post_v1_auth_login({"email": "i@x.org", "password": "pw"})[0]["data"][
        "access_token"
    ]
    body_ok, st_ok = auth_service.admin_list_audit(f"Bearer {ad_tok}", limit=10)
    assert st_ok == 200
    assert body_ok["ok"] is True
    body_bad, st_bad = auth_service.admin_list_audit(f"Bearer {ins_tok}", limit=10)
    assert st_bad == 403
    assert body_bad["error"]["code"] == "forbidden"


def test_dispatch_admin_audit_parses_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "a3.db"))
    auth_service.create_user("a@x.org", "pw", role="admin")
    tok = api.post_v1_auth_login({"email": "a@x.org", "password": "pw"})[0]["data"][
        "access_token"
    ]
    out = auth_service.try_dispatch_admin_audit(
        "GET",
        "/api/v1/admin/audit?limit=2",
        f"Bearer {tok}",
    )
    assert out is not None
    body, st = out
    assert st == 200
    assert len(body["data"]["events"]) <= 2
