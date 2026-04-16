"""POST /api/v1/auth/login and auth_service."""

from __future__ import annotations

import api
import auth_service
import config


def test_login_success_returns_v1_envelope_and_tokens(tmp_path, monkeypatch):
    db = tmp_path / "auth.sqlite"
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(db))
    monkeypatch.setattr(config, "ACCESS_TOKEN_TTL_SEC", 60)
    monkeypatch.setattr(config, "REFRESH_TOKEN_TTL_SEC", 120)

    auth_service.create_user("coach@example.com", "secret-pass", role="instructor")
    body, status = api.post_v1_auth_login(
        {"email": "Coach@Example.com", "password": "secret-pass"}
    )
    assert status == 200
    assert body["ok"] is True
    assert body["meta"]["api_version"] == "1"
    data = body["data"]
    assert data["token_type"] == "Bearer"
    assert data["expires_in"] == 60
    assert len(data["access_token"]) > 20
    assert len(data["refresh_token"]) > 20
    assert data["user"]["email"] == "coach@example.com"
    assert data["user"]["role"] == "instructor"
    assert "password" not in data["user"]


def test_login_invalid_password(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "a.db"))
    auth_service.create_user("u@x.org", "good")
    body, status = api.post_v1_auth_login({"email": "u@x.org", "password": "bad"})
    assert status == 401
    assert body["ok"] is False
    assert body["error"]["code"] == "invalid_credentials"


def test_login_unknown_email(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "b.db"))
    body, status = api.post_v1_auth_login({"email": "nobody@x.org", "password": "x"})
    assert status == 401
    assert body["error"]["code"] == "invalid_credentials"


def test_login_missing_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "c.db"))
    body, status = api.post_v1_auth_login({"email": "", "password": ""})
    assert status == 200
    assert body["ok"] is False
    assert body["error"]["code"] == "email_and_password_required"


def test_tokens_stored_hashed_not_plaintext(tmp_path, monkeypatch):
    import auth_db

    db = tmp_path / "d.db"
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(db))
    auth_service.create_user("t@t.t", "pw")
    api.post_v1_auth_login({"email": "t@t.t", "password": "pw"})
    with auth_db.connection() as conn:
        rows = conn.execute("SELECT token_hash, kind FROM auth_tokens").fetchall()
    assert len(rows) == 2
    kinds = {r["kind"] for r in rows}
    assert kinds == {"access", "refresh"}
    for r in rows:
        assert len(r["token_hash"]) == 64  # sha256 hex
        assert "$" not in r["token_hash"]
