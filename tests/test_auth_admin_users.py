"""Admin-only /api/v1/admin/users* endpoints."""

from __future__ import annotations

import api
import auth_service
import config


def _admin_bearer(tmp_path, monkeypatch) -> str:
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "admin.db"))
    auth_service.create_user("admin@x.org", "secret", role="admin")
    body, st = api.post_v1_auth_login({"email": "admin@x.org", "password": "secret"})
    assert st == 200
    return str(body["data"]["access_token"])


def _dispatch(
    method: str,
    path: str,
    bearer: str | None,
    payload: dict | None = None,
):
    auth = f"Bearer {bearer}" if bearer else None
    return api.dispatch_v1_admin_users(method, path, auth, payload)


def test_list_users_requires_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "a1.db"))
    auth_service.create_user("ins@x.org", "p", role="instructor")
    body, _ = api.post_v1_auth_login({"email": "ins@x.org", "password": "p"})
    tok = str(body["data"]["access_token"])
    out = _dispatch("GET", "/api/v1/admin/users", tok)
    assert out is not None
    body2, st = out
    assert st == 403
    assert body2["error"]["code"] == "forbidden"


def test_list_users_success(tmp_path, monkeypatch):
    tok = _admin_bearer(tmp_path, monkeypatch)
    out = _dispatch("GET", "/api/v1/admin/users", tok)
    assert out is not None
    body, st = out
    assert st == 200
    assert body["ok"] is True
    users = body["data"]["users"]
    assert len(users) == 1
    assert set(users[0].keys()) == {"id", "email", "role", "is_active", "created_at"}
    assert "password_hash" not in users[0]


def test_create_user_success(tmp_path, monkeypatch):
    tok = _admin_bearer(tmp_path, monkeypatch)
    out = _dispatch(
        "POST",
        "/api/v1/admin/users",
        tok,
        {"email": "new@x.org", "password": "long-password-1", "role": "viewer"},
    )
    assert out is not None
    body, st = out
    assert st == 200
    assert body["data"]["user"]["email"] == "new@x.org"
    assert body["data"]["user"]["role"] == "viewer"


def test_create_duplicate_email(tmp_path, monkeypatch):
    tok = _admin_bearer(tmp_path, monkeypatch)
    pl = {"email": "dup@x.org", "password": "dup-password-1"}
    assert _dispatch("POST", "/api/v1/admin/users", tok, pl)[1] == 200
    body2, st2 = _dispatch("POST", "/api/v1/admin/users", tok, pl)
    assert st2 == 200
    assert body2["error"]["code"] == "email_already_exists"


def test_disable_self_forbidden(tmp_path, monkeypatch):
    tok = _admin_bearer(tmp_path, monkeypatch)
    uid = 1
    body, st = _dispatch("POST", f"/api/v1/admin/users/{uid}/disable", tok, {})
    assert st == 403
    assert body["error"]["code"] == "cannot_disable_self"


def test_disable_enable_and_role(tmp_path, monkeypatch):
    tok = _admin_bearer(tmp_path, monkeypatch)
    _dispatch(
        "POST",
        "/api/v1/admin/users",
        tok,
        {"email": "bob@x.org", "password": "pw", "role": "instructor"},
    )
    uid = 2
    body, st = _dispatch("POST", f"/api/v1/admin/users/{uid}/disable", tok, {})
    assert st == 200
    assert body["data"]["user"]["is_active"] is False

    body2, st2 = _dispatch("POST", f"/api/v1/admin/users/{uid}/enable", tok, {})
    assert st2 == 200
    assert body2["data"]["user"]["is_active"] is True

    body3, st3 = _dispatch(
        "POST",
        f"/api/v1/admin/users/{uid}/role",
        tok,
        {"role": "viewer"},
    )
    assert st3 == 200
    assert body3["data"]["user"]["role"] == "viewer"


def test_missing_bearer(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "mb.db"))
    out = _dispatch("GET", "/api/v1/admin/users", None)
    assert out is not None
    body, st = out
    assert st == 401
    assert body["error"]["code"] == "missing_bearer_token"


def test_user_not_found(tmp_path, monkeypatch):
    tok = _admin_bearer(tmp_path, monkeypatch)
    body, st = _dispatch("POST", "/api/v1/admin/users/999/disable", tok, {})
    assert st == 404
    assert body["error"]["code"] == "user_not_found"
