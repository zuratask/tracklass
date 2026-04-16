"""POST /api/attendance logic (api.post_attendance_action)."""
from __future__ import annotations

import api
import app


def test_post_attendance_end_calls_end(monkeypatch):
    called: list[str] = []

    def end() -> None:
        called.append("end")

    monkeypatch.setattr(app, "_attendance_end", end)
    assert api.post_attendance_action({"action": "end"}) == {"ok": True}
    assert called == ["end"]


def test_post_attendance_start_with_known_class_id(monkeypatch):
    started: list[str | None] = []

    def fake_start(auto_class_id: str | None = None, *, from_scheduler: bool = False) -> None:
        started.append(auto_class_id)

    state = {
        "classes": [{"id": "c1", "name": "A"}],
        "attendance": {"active": False},
    }

    monkeypatch.setattr(app, "_load", lambda: state)
    monkeypatch.setattr(app, "_save", lambda x: None)
    monkeypatch.setattr(app, "_attendance_start", fake_start)
    assert api.post_attendance_action({"action": "start", "class_id": "c1"}) == {"ok": True}
    assert started == ["c1"]


def test_post_attendance_start_unknown_class_id_falls_back(monkeypatch):
    started: list[str | None] = []

    def fake_start(auto_class_id: str | None = None, *, from_scheduler: bool = False) -> None:
        started.append(auto_class_id)

    state = {
        "classes": [{"id": "c1", "name": "A"}],
        "attendance": {"active": False},
    }

    monkeypatch.setattr(app, "_load", lambda: state)
    monkeypatch.setattr(app, "_save", lambda x: None)
    monkeypatch.setattr(app, "_attendance_start", fake_start)
    assert api.post_attendance_action({"action": "start", "class_id": "missing"}) == {"ok": True}
    assert started == [None]


def test_post_attendance_unknown_action():
    assert api.post_attendance_action({"action": "pause"}) == {
        "ok": False,
        "error": "unknown_action",
    }


def test_post_attendance_start_when_already_active_no_op(monkeypatch):
    started: list[str | None] = []

    def fake_start(auto_class_id: str | None = None, *, from_scheduler: bool = False) -> None:
        started.append(auto_class_id)

    state = {
        "classes": [{"id": "c1", "name": "A"}],
        "attendance": {"active": True},
    }

    monkeypatch.setattr(app, "_load", lambda: state)
    monkeypatch.setattr(app, "_save", lambda x: None)
    monkeypatch.setattr(app, "_attendance_start", fake_start)
    assert api.post_attendance_action({"action": "start", "class_id": "c1"}) == {"ok": True}
    assert started == []
