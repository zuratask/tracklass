"""Bearer access token validation for /api/v1 (excluding login)."""

from __future__ import annotations

import hashlib

import pytest

import api
import auth_db
import auth_password
import auth_service
import config


def test_resolve_missing_authorization():
    u, err, st = auth_service.resolve_authorization_header(None)
    assert u is None and err == "missing_bearer_token" and st == 401


def test_resolve_invalid_scheme():
    u, err, st = auth_service.resolve_authorization_header("Basic abc")
    assert err == "invalid_authorization" and st == 401


def test_resolve_unknown_token(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "z.db"))
    auth_service.create_user("a@b.c", "pw")
    u, err, st = auth_service.resolve_authorization_header("Bearer totally-wrong")
    assert err == "invalid_token" and st == 401


def test_resolve_happy_path(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "y.db"))
    auth_service.create_user("coach@x.org", "secret", role="instructor")
    body, _ = api.post_v1_auth_login({"email": "coach@x.org", "password": "secret"})
    tok = body["data"]["access_token"]
    u, err, st = auth_service.resolve_authorization_header(f"Bearer {tok}")
    assert err is None and st == 200
    assert u["email"] == "coach@x.org"
    assert u["role"] == "instructor"


def test_resolve_viewer_can_authenticate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "v.db"))
    auth_service.create_user("v@x.org", "pw", role="viewer")
    body, _ = api.post_v1_auth_login({"email": "v@x.org", "password": "pw"})
    tok = body["data"]["access_token"]
    u, err, _ = auth_service.resolve_authorization_header(f"Bearer {tok}")
    assert err is None
    assert auth_service.role_can_read_poll(u["role"])
    assert not auth_service.role_can_mutate_v1(u["role"])


def test_resolve_expired_token(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "e.db"))
    auth_service.create_user("e@x.org", "pw")
    body, _ = api.post_v1_auth_login({"email": "e@x.org", "password": "pw"})
    tok = body["data"]["access_token"]
    th = hashlib.sha256(tok.encode("utf-8")).hexdigest()
    with auth_db.connection() as conn:
        conn.execute(
            "UPDATE auth_tokens SET expires_at = ? WHERE token_hash = ? AND kind = 'access'",
            ("2000-01-01T00:00:00Z", th),
        )
        conn.commit()
    u, err, st = auth_service.resolve_authorization_header(f"Bearer {tok}")
    assert u is None and err == "token_expired" and st == 401


def test_resolve_inactive_user(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "i.db"))
    auth_service.create_user("i@x.org", "pw")
    body, _ = api.post_v1_auth_login({"email": "i@x.org", "password": "pw"})
    tok = body["data"]["access_token"]
    with auth_db.connection() as conn:
        conn.execute("UPDATE users SET is_active = 0 WHERE email = ?", ("i@x.org",))
        conn.commit()
    u, err, st = auth_service.resolve_authorization_header(f"Bearer {tok}")
    assert u is None and err == "account_disabled" and st == 403


def test_resolve_unknown_role_in_db(tmp_path, monkeypatch):
    """Legacy or hand-edited rows with a non-canonical role are rejected."""
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "r.db"))
    ph = auth_password.hash_password("pw")
    with auth_db.connection() as conn:
        conn.execute(
            "INSERT INTO users (email, password_hash, role, is_active, created_at) VALUES (?, ?, ?, 1, ?)",
            ("badrole@x.org", ph, "superuser", "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    body, _ = api.post_v1_auth_login({"email": "badrole@x.org", "password": "pw"})
    tok = body["data"]["access_token"]
    u, err, st = auth_service.resolve_authorization_header(f"Bearer {tok}")
    assert u is None and err == "forbidden" and st == 403


def test_create_user_rejects_unknown_role(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "roles.db"))
    with pytest.raises(ValueError, match="role must be one of"):
        auth_service.create_user("x@y.z", "pw", role="superuser")


def test_normalized_role_helpers():
    assert auth_service.normalized_role("Admin") == "admin"
    assert auth_service.normalized_role("nope") is None
    assert auth_service.role_can_read_poll("viewer")
    assert auth_service.role_can_mutate_v1("instructor")
    assert not auth_service.role_can_mutate_v1("viewer")
