"""POST /api/v1/auth/change-password (Bearer, current password, session revocation)."""

from __future__ import annotations

import api
import auth_db
import auth_service
import config


def _login(tmp_path, monkeypatch, password: str = "originalpw") -> tuple[str, str]:
    monkeypatch.setattr(config, "AUTH_DB_PATH", str(tmp_path / "cp.db"))
    monkeypatch.setattr(config, "ACCESS_TOKEN_TTL_SEC", 3600)
    monkeypatch.setattr(config, "REFRESH_TOKEN_TTL_SEC", 7200)
    auth_service.create_user("ch@x.org", password, role="instructor")
    body, st = api.post_v1_auth_login({"email": "ch@x.org", "password": password})
    assert st == 200
    d = body["data"]
    return d["access_token"], d["refresh_token"]


def test_change_password_success_revokes_all_tokens(tmp_path, monkeypatch):
    access, refresh = _login(tmp_path, monkeypatch)
    hdr = f"Bearer {access}"

    body, st = api.post_v1_auth_change_password(
        hdr,
        {"current_password": "originalpw", "new_password": "new-secret-9"},
    )
    assert st == 200
    assert body["ok"] is True
    assert body["data"]["password_changed"] is True
    assert body["data"]["all_sessions_revoked"] is True

    u, err, _ = auth_service.resolve_authorization_header(hdr)
    assert u is None and err == "invalid_token"

    body_r, st_r = api.post_v1_auth_refresh({"refresh_token": refresh})
    assert st_r == 401
    assert body_r["error"]["code"] == "refresh_token_revoked"

    body_in, st_in = api.post_v1_auth_login(
        {"email": "ch@x.org", "password": "new-secret-9"}
    )
    assert st_in == 200 and body_in["ok"] is True

    body_old, st_old = api.post_v1_auth_login(
        {"email": "ch@x.org", "password": "originalpw"}
    )
    assert st_old == 401
    assert body_old["ok"] is False


def test_change_password_audit_row(tmp_path, monkeypatch):
    access, _ = _login(tmp_path, monkeypatch)
    api.post_v1_auth_change_password(
        f"Bearer {access}",
        {"current_password": "originalpw", "new_password": "another-one-8"},
    )
    with auth_db.connection() as conn:
        row = conn.execute(
            "SELECT action FROM audit_events WHERE action = ? ORDER BY id DESC LIMIT 1",
            ("password_changed",),
        ).fetchone()
    assert row is not None


def test_change_password_invalid_current(tmp_path, monkeypatch):
    access, _ = _login(tmp_path, monkeypatch)
    body, st = api.post_v1_auth_change_password(
        f"Bearer {access}",
        {"current_password": "nope", "new_password": "valid-new-88"},
    )
    assert st == 200
    assert body["ok"] is False
    assert body["error"]["code"] == "invalid_current_password"
    u, err, _ = auth_service.resolve_authorization_header(f"Bearer {access}")
    assert err is None and u["email"] == "ch@x.org"


def test_change_password_new_too_short(tmp_path, monkeypatch):
    access, _ = _login(tmp_path, monkeypatch)
    body, st = api.post_v1_auth_change_password(
        f"Bearer {access}",
        {"current_password": "originalpw", "new_password": "short"},
    )
    assert st == 200
    assert body["error"]["code"] == "new_password_too_short"


def test_change_password_new_must_differ(tmp_path, monkeypatch):
    access, _ = _login(tmp_path, monkeypatch)
    body, st = api.post_v1_auth_change_password(
        f"Bearer {access}",
        {"current_password": "originalpw", "new_password": "originalpw"},
    )
    assert st == 200
    assert body["error"]["code"] == "new_password_must_differ"


def test_change_password_requires_bearer(tmp_path, monkeypatch):
    _login(tmp_path, monkeypatch)
    body, st = api.post_v1_auth_change_password(
        None,
        {"current_password": "originalpw", "new_password": "something-8"},
    )
    assert st == 401
    assert body["error"]["code"] == "missing_bearer_token"
