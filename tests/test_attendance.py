"""Tests for attendance session helpers and start/end flows."""
from __future__ import annotations

import datetime as dt

import pytest

import attendance


def test_ensure_attendance_fills_missing_keys():
    data: dict = {"attendance": {"active": True}}
    attendance.ensure_attendance(data)
    att = data["attendance"]
    for k in attendance.DEFAULT_ATTENDANCE:
        assert k in att


def test_ensure_attendance_replaces_non_dict():
    data: dict = {"attendance": "bad"}
    attendance.ensure_attendance(data)
    assert data["attendance"] == dict(attendance.DEFAULT_ATTENDANCE)


def test_class_id_exists():
    cur = {"classes": [{"id": "abc"}, {"id": "def"}]}
    assert attendance.class_id_exists(cur, "def") is True
    assert attendance.class_id_exists(cur, "missing") is False
    assert attendance.class_id_exists(cur, "  ") is False


def test_try_lock_baseline_sets_entry0_when_active():
    cur = {
        "entry": 10,
        "exit": 2,
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "active": True,
            "baseline_locked": False,
        },
    }
    attendance.try_lock_baseline(cur)
    assert cur["attendance"]["baseline_locked"] is True
    assert cur["attendance"]["entry0"] == 10
    assert cur["attendance"]["exit0"] == 2


def test_try_lock_baseline_noop_when_not_active():
    cur = {
        "entry": 10,
        "exit": 2,
        "attendance": {**attendance.DEFAULT_ATTENDANCE, "active": False},
    }
    attendance.try_lock_baseline(cur)
    assert cur["attendance"]["baseline_locked"] is False


def test_class_attendance_display_inactive():
    st = {"attendance": {**attendance.DEFAULT_ATTENDANCE, "active": False}}
    assert attendance.class_attendance_display(st) == ("—", "—", "—")


def test_class_attendance_display_active_unlocked_baseline():
    st = {
        "entry": 5,
        "exit": 1,
        "stay": 3,
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "active": True,
            "baseline_locked": False,
        },
    }
    assert attendance.class_attendance_display(st) == ("3", "…", "…")


def test_class_attendance_display_with_baseline():
    st = {
        "entry": 12,
        "exit": 5,
        "stay": 7,
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "active": True,
            "baseline_locked": True,
            "entry0": 10,
            "exit0": 3,
        },
    }
    assert attendance.class_attendance_display(st) == ("7", "2", "2")


def test_attendance_start_manual_saves_and_sets_flags():
    state: dict = {
        "entry": 1,
        "exit": 2,
        "attendance": dict(attendance.DEFAULT_ATTENDANCE),
    }
    saves: list[dict] = []

    def load():
        return state

    def save(data: dict) -> None:
        saves.append(data)

    attendance.attendance_start(load, save, None, from_scheduler=False)

    assert state["attendance"]["active"] is True
    assert state["attendance"]["schedule_tick_start"] is False
    assert state["attendance"]["auto_from_class_id"] is None
    assert state["attendance"]["baseline_locked"] is True
    assert saves and saves[-1] is state


def test_attendance_start_scheduler_sets_class_id():
    state: dict = {
        "entry": None,
        "exit": None,
        "attendance": dict(attendance.DEFAULT_ATTENDANCE),
    }

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    attendance.attendance_start(load, save, "cid9", from_scheduler=True)

    assert state["attendance"]["auto_from_class_id"] == "cid9"
    assert state["attendance"]["schedule_tick_start"] is True


def test_attendance_end_writes_record_and_resets(monkeypatch):
    captured: list[dict] = []
    monkeypatch.setattr("attendance.state_store.append_attendance_record", captured.append)

    fixed = dt.datetime(2026, 6, 15, 10, 0, 0, tzinfo=dt.timezone.utc)
    real_datetime = dt.datetime

    class FrozenDatetime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    monkeypatch.setattr(attendance, "datetime", FrozenDatetime)

    state: dict = {
        "entry": 4,
        "exit": 2,
        "stay": 1,
        "classes": [
            {"id": "c1", "name": "Spin", "end_time": "2026-06-15T12:00:00"}
        ],
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "active": True,
            "auto_from_class_id": "c1",
            "baseline_locked": True,
            "entry0": 1,
            "exit0": 0,
            "started_at": "2026-06-15 09:00 UTC",
        },
    }

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    attendance.attendance_end(load, save)

    assert len(captured) == 1
    rec = captured[0]
    assert rec["class_id"] == "c1"
    assert rec["class_name"] == "Spin"
    assert rec["present"] == "1"
    assert rec["arrived"] == "3"
    assert rec["departed"] == "2"
    assert rec["ended_at"] == "2026-06-15 10:00:00 UTC"
    assert state["attendance"]["active"] is False
    assert state["attendance"]["suppress_auto_until_iso"] == "2026-06-15T12:00:00"


def test_attendance_end_inactive_does_not_append(monkeypatch):
    called: list[dict] = []
    monkeypatch.setattr(
        "attendance.state_store.append_attendance_record", lambda r: called.append(r)
    )

    state: dict = {
        "attendance": {**attendance.DEFAULT_ATTENDANCE, "active": False},
    }

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    attendance.attendance_end(load, save)

    assert called == []
