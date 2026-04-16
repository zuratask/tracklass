"""Versioned /api/v1/* response mapping (parallel to legacy /api/*)."""

from __future__ import annotations

import api


def test_v1_poll_response_wraps_get_poll_state(monkeypatch):
    monkeypatch.setattr(api, "get_poll_state", lambda: {"entry": 3})
    out = api.v1_poll_response()
    assert out == {
        "ok": True,
        "data": {"entry": 3},
        "meta": {"api_version": "1"},
    }


def test_v1_response_from_class_legacy_success():
    body, status = api.v1_response_from_class_legacy(
        {"ok": True, "classes": [{"id": "a"}]}
    )
    assert status == 200
    assert body["ok"] is True
    assert body["data"] == {"classes": [{"id": "a"}]}
    assert body["meta"]["api_version"] == "1"


def test_v1_response_from_class_legacy_error():
    body, status = api.v1_response_from_class_legacy(
        {"ok": False, "error": "unknown_action"}
    )
    assert status == 200
    assert body["ok"] is False
    assert body["error"] == {"code": "unknown_action"}
    assert body["meta"]["api_version"] == "1"


def test_v1_response_from_attendance_legacy_success():
    body, status = api.v1_response_from_attendance_legacy({"ok": True})
    assert status == 200
    assert body == {
        "ok": True,
        "data": {},
        "meta": {"api_version": "1"},
    }


def test_v1_response_from_attendance_legacy_error():
    body, status = api.v1_response_from_attendance_legacy(
        {"ok": False, "error": "unknown_action"}
    )
    assert status == 200
    assert body["error"]["code"] == "unknown_action"


def test_route_v1_constants_match_v1_path():
    assert api.ROUTE_V1_POLL == api.v1_path("poll")
    assert api.ROUTE_V1_CLASS == api.v1_path("class")
    assert api.ROUTE_V1_ATTENDANCE == api.v1_path("attendance")


def test_v1_route_table_covers_documented_endpoints():
    methods_paths = set(api.V1_ROUTE_TABLE)
    assert methods_paths == {
        ("GET", "/api/v1/poll"),
        ("POST", "/api/v1/class"),
        ("POST", "/api/v1/attendance"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/refresh"),
        ("POST", "/api/v1/auth/logout"),
        ("POST", "/api/v1/auth/change-password"),
        ("GET", "/api/v1/admin/users"),
        ("POST", "/api/v1/admin/users"),
        ("GET", "/api/v1/admin/audit"),
    }
