"""In-memory rate limits on POST /api/v1/auth/login (failed attempts)."""

from __future__ import annotations

import api
import auth_service
import config
import login_rate_limit


def test_login_rate_limit_blocks_after_max_failures_per_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "rl.db"))
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_WINDOW_SEC", 3600)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP", 3)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL", 100)
    auth_service.create_user("victim@x.org", "right-password-8", role="viewer")
    login_rate_limit.reset_for_tests()

    for _ in range(3):
        body, st = api.post_v1_auth_login(
            {"email": "victim@x.org", "password": "wrong"},
            client_ip="203.0.113.9",
        )
        assert st == 401
        assert body["error"]["code"] == "invalid_credentials"

    body429, st429 = api.post_v1_auth_login(
        {"email": "victim@x.org", "password": "right-password-8"},
        client_ip="203.0.113.9",
    )
    assert st429 == 429
    assert body429["ok"] is False
    assert body429["error"]["code"] == "too_many_attempts"
    assert body429["meta"]["retry_after_seconds"] >= 1


def test_login_rate_limit_per_email_independent_of_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "rl2.db"))
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_WINDOW_SEC", 3600)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP", 100)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL", 2)
    auth_service.create_user("e2@x.org", "pw", role="viewer")
    login_rate_limit.reset_for_tests()

    api.post_v1_auth_login(
        {"email": "e2@x.org", "password": "bad"}, client_ip="10.0.0.1"
    )
    api.post_v1_auth_login(
        {"email": "e2@x.org", "password": "bad"}, client_ip="10.0.0.2"
    )
    body, st = api.post_v1_auth_login(
        {"email": "e2@x.org", "password": "pw"}, client_ip="10.0.0.3"
    )
    assert st == 429
    assert body["error"]["code"] == "too_many_attempts"


def test_successful_login_clears_counters(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "rl3.db"))
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_WINDOW_SEC", 3600)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP", 5)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL", 5)
    auth_service.create_user("ok@x.org", "secret-88", role="viewer")
    login_rate_limit.reset_for_tests()

    api.post_v1_auth_login(
        {"email": "ok@x.org", "password": "bad"}, client_ip="198.51.100.1"
    )
    body_ok, st_ok = api.post_v1_auth_login(
        {"email": "ok@x.org", "password": "secret-88"}, client_ip="198.51.100.1"
    )
    assert st_ok == 200 and body_ok["ok"] is True

    for _ in range(5):
        b, s = api.post_v1_auth_login(
            {"email": "ok@x.org", "password": "bad"}, client_ip="198.51.100.1"
        )
        assert s == 401
    b6, s6 = api.post_v1_auth_login(
        {"email": "ok@x.org", "password": "bad"}, client_ip="198.51.100.1"
    )
    assert s6 == 429


def test_login_rate_limited_writes_audit_row(tmp_path, monkeypatch):
    import auth_db

    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "rl4.db"))
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_WINDOW_SEC", 3600)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP", 1)
    monkeypatch.setattr(config, "LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL", 100)
    auth_service.create_user("aud@x.org", "pw", role="viewer")
    login_rate_limit.reset_for_tests()

    api.post_v1_auth_login(
        {"email": "aud@x.org", "password": "bad"}, client_ip="192.0.2.50"
    )
    api.post_v1_auth_login(
        {"email": "aud@x.org", "password": "pw"}, client_ip="192.0.2.50"
    )

    with auth_db.connection() as conn:
        row = conn.execute(
            "SELECT action FROM audit_events WHERE action = ? ORDER BY id DESC LIMIT 1",
            ("login_rate_limited",),
        ).fetchone()
    assert row is not None
