"""POST /api/v1/auth/refresh and /api/v1/auth/logout."""

from __future__ import annotations

import hashlib

import api
import auth_db
import auth_service
import config


def _login_tokens(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "rl.db"))
    monkeypatch.setattr(config, "ACCESS_TOKEN_TTL_SEC", 3600)
    monkeypatch.setattr(config, "REFRESH_TOKEN_TTL_SEC", 7200)
    auth_service.create_user("u@x.org", "pw", role="instructor")
    body, st = api.post_v1_auth_login({"email": "u@x.org", "password": "pw"})
    assert st == 200
    d = body["data"]
    return d["access_token"], d["refresh_token"]


def test_refresh_returns_new_pair_and_invalidates_old_access(tmp_path, monkeypatch):
    access1, refresh1 = _login_tokens(tmp_path, monkeypatch)
    u1, e1, _ = auth_service.resolve_authorization_header(f"Bearer {access1}")
    assert e1 is None

    body, st = api.post_v1_auth_refresh({"refresh_token": refresh1})
    assert st == 200
    access2 = body["data"]["access_token"]
    refresh2 = body["data"]["refresh_token"]
    assert access2 != access1 and refresh2 != refresh1

    u_old, err_old, _ = auth_service.resolve_authorization_header(f"Bearer {access1}")
    assert u_old is None and err_old == "invalid_token"

    u_new, err_new, _ = auth_service.resolve_authorization_header(f"Bearer {access2}")
    assert err_new is None and u_new["email"] == "u@x.org"


def test_refresh_fails_after_second_use_of_same_refresh(tmp_path, monkeypatch):
    _, refresh1 = _login_tokens(tmp_path, monkeypatch)
    body1, st1 = api.post_v1_auth_refresh({"refresh_token": refresh1})
    assert st1 == 200
    body2, st2 = api.post_v1_auth_refresh({"refresh_token": refresh1})
    assert st2 == 401
    assert body2["error"]["code"] == "refresh_token_revoked"


def test_refresh_invalid_token(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "inv.db"))
    body, st = api.post_v1_auth_refresh({"refresh_token": "nope-not-real"})
    assert st == 401
    assert body["error"]["code"] == "invalid_refresh_token"


def test_refresh_expired(tmp_path, monkeypatch):
    _, refresh = _login_tokens(tmp_path, monkeypatch)
    rh = hashlib.sha256(refresh.encode("utf-8")).hexdigest()
    with auth_db.connection() as conn:
        conn.execute(
            "UPDATE auth_tokens SET expires_at = ? WHERE token_hash = ? AND kind = 'refresh'",
            ("2000-01-01T00:00:00Z", rh),
        )
        conn.commit()
    body, st = api.post_v1_auth_refresh({"refresh_token": refresh})
    assert st == 401
    assert body["error"]["code"] == "refresh_token_expired"


def test_logout_revokes_session(tmp_path, monkeypatch):
    access, refresh = _login_tokens(tmp_path, monkeypatch)
    body, st = api.post_v1_auth_logout({"refresh_token": refresh})
    assert st == 200
    assert body["ok"] is True
    assert body["data"]["logged_out"] is True

    _, err_a, _ = auth_service.resolve_authorization_header(f"Bearer {access}")
    assert err_a == "invalid_token"
    body2, st2 = api.post_v1_auth_refresh({"refresh_token": refresh})
    assert st2 == 401
    assert body2["error"]["code"] == "refresh_token_revoked"


def test_refresh_requires_body_field(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "req.db"))
    body, st = api.post_v1_auth_refresh({})
    assert st == 200
    assert body["error"]["code"] == "refresh_token_required"
