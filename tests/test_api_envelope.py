"""Future /api/v1/ envelope helpers (not used by legacy routes yet)."""

from __future__ import annotations

import api


def test_v1_path_builds_under_prefix():
    assert api.v1_path("poll") == "/api/v1/poll"
    assert api.v1_path("/classes") == "/api/v1/classes"
    assert api.v1_path("") == "/api/v1"


def test_v1_success_wraps_payload():
    assert api.v1_success({"entry": 1}) == {
        "ok": True,
        "data": {"entry": 1},
        "meta": {"api_version": "1"},
    }
    assert api.v1_success({}, api_version="2") == {
        "ok": True,
        "data": {},
        "meta": {"api_version": "2"},
    }


def test_v1_error_structure():
    assert api.v1_error(code="bad_request") == {
        "ok": False,
        "error": {"code": "bad_request"},
        "meta": {"api_version": "1"},
    }
    assert api.v1_error(code="x", message="nope") == {
        "ok": False,
        "error": {"code": "x", "message": "nope"},
        "meta": {"api_version": "1"},
    }
