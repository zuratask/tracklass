"""Minimal HTML auth UI assets (login + app shell)."""

from __future__ import annotations

from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent


def test_login_page_calls_v1_login():
    text = (_REPO / "templates" / "login.html").read_text(encoding="utf-8")
    assert "/api/v1/auth/login" in text
    assert "GVAuth" in text or "auth_ui.js" in text


def test_app_shell_verifies_poll():
    text = (_REPO / "templates" / "app_shell.html").read_text(encoding="utf-8")
    assert "ensureAuthenticated" in text
    assert "btn-logout" in text
    assert "account_password.js" in text
    assert "form-change-password" in text


def test_auth_ui_js_exports_gvauth():
    text = (_REPO / "static" / "auth_ui.js").read_text(encoding="utf-8")
    assert "GVAuth" in text
    assert "/api/v1/auth/logout" in text
    assert "/api/v1/auth/refresh" in text
    assert "authorizedFetch" in text
    assert "showToast" in text


def test_app_admin_js_wires_admin_api():
    text = (_REPO / "static" / "app_admin.js").read_text(encoding="utf-8")
    assert "/api/v1/admin/users" in text
    assert "/api/v1/admin/audit" in text
    assert "GVAuth.authorizedFetch" in text


def test_app_ops_js_uses_v1_ops_api():
    text = (_REPO / "static" / "app_ops.js").read_text(encoding="utf-8")
    assert "/api/v1/poll" in text
    assert "/api/v1/class" in text
    assert "/api/v1/attendance" in text


def test_account_password_js_calls_change_password():
    text = (_REPO / "static" / "account_password.js").read_text(encoding="utf-8")
    assert "/api/v1/auth/change-password" in text
    assert "GVAuth.authorizedFetch" in text


def test_app_shell_has_mutation_placeholder():
    text = (_REPO / "templates" / "app_shell.html").read_text(encoding="utf-8")
    assert "__MUTATION_TOKEN_META__" in text
    assert "app-toast-host" in text


def test_render_app_shell_substitutes_mutation_meta():
    import handlers

    html = handlers.render_app_shell_html()
    assert "__MUTATION_TOKEN_META__" not in html
