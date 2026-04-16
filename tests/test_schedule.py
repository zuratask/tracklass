"""Tests for class-window scheduling (frozen wall clock via datetime subclass)."""
from __future__ import annotations

import datetime as dt

import pytest

import attendance
import schedule


def _patch_schedule_zone(monkeypatch: pytest.MonkeyPatch, tz_name: str) -> None:
    monkeypatch.setenv(schedule.SCHEDULE_TZ_ENV, tz_name)


def _patch_schedule_datetime(monkeypatch: pytest.MonkeyPatch, wall: dt.datetime) -> None:
    """Freeze schedule's view of time; keeps datetime(...) and fromisoformat working."""
    real = dt.datetime

    class FrozenDatetime(real):
        @classmethod
        def now(cls, tz=None):
            if tz == dt.timezone.utc:
                return wall.astimezone(dt.timezone.utc)
            if tz is None:
                return wall.replace(tzinfo=None)
            return wall.astimezone(tz) if wall.tzinfo else wall.replace(tzinfo=tz)

    monkeypatch.setattr(schedule, "datetime", FrozenDatetime)


def test_parse_class_time_datetime_local_without_seconds(monkeypatch):
    _patch_schedule_zone(monkeypatch, "UTC")
    tz = schedule.schedule_zone()
    assert schedule.parse_class_time("2026-06-15T10:30", tz) == dt.datetime(
        2026, 6, 15, 10, 30, 0, tzinfo=tz
    )


def test_schedule_tick_auto_starts_when_now_inside_window(monkeypatch):
    _patch_schedule_zone(monkeypatch, "UTC")
    wall = dt.datetime(2026, 6, 15, 11, 0, 0, tzinfo=dt.timezone.utc)
    _patch_schedule_datetime(monkeypatch, wall)

    state: dict = {
        "attendance": dict(attendance.DEFAULT_ATTENDANCE),
        "classes": [
            {
                "id": "c1",
                "name": "Yoga",
                "start_time": "2026-06-15T10:00:00",
                "end_time": "2026-06-15T12:00:00",
            }
        ],
    }
    logs: list[str] = []

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    def append_log(line: str) -> None:
        logs.append(line)

    schedule.schedule_tick(load, save, append_log)

    assert state["attendance"]["active"] is True
    assert state["attendance"]["auto_from_class_id"] == "c1"
    assert state["attendance"]["schedule_tick_start"] is True
    assert any("schedule_auto_start" in ln for ln in logs)


def test_schedule_tick_auto_ends_at_class_end(monkeypatch):
    _patch_schedule_zone(monkeypatch, "UTC")
    wall = dt.datetime(2026, 6, 15, 12, 1, 0, tzinfo=dt.timezone.utc)
    _patch_schedule_datetime(monkeypatch, wall)

    state: dict = {
        "entry": 5,
        "exit": 3,
        "stay": 2,
        "classes": [
            {
                "id": "c1",
                "name": "Yoga",
                "start_time": "2026-06-15T10:00:00",
                "end_time": "2026-06-15T12:00:00",
            }
        ],
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "active": True,
            "auto_from_class_id": "c1",
            "baseline_locked": True,
            "entry0": 1,
            "exit0": 1,
            "started_at": "2026-06-15 09:00 UTC",
        },
    }
    logs: list[str] = []

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    monkeypatch.setattr("attendance.state_store.append_attendance_record", lambda r: None)

    schedule.schedule_tick(load, save, logs.append)

    assert state["attendance"]["active"] is False
    assert any("schedule_auto_end" in ln for ln in logs)


def test_schedule_tick_respects_suppress_until_before_expiry(monkeypatch):
    _patch_schedule_zone(monkeypatch, "UTC")
    wall = dt.datetime(2026, 6, 15, 11, 0, 0, tzinfo=dt.timezone.utc)
    _patch_schedule_datetime(monkeypatch, wall)

    state: dict = {
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "suppress_auto_until_iso": "2026-06-15T20:00:00",
        },
        "classes": [
            {
                "id": "c1",
                "name": "Yoga",
                "start_time": "2026-06-15T10:00:00",
                "end_time": "2026-06-15T12:00:00",
            }
        ],
    }
    logs: list[str] = []

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    schedule.schedule_tick(load, save, logs.append)

    assert state["attendance"]["active"] is False
    assert state["attendance"]["suppress_auto_until_iso"] == "2026-06-15T20:00:00"
    assert not any("schedule_auto_start" in ln for ln in logs)


def test_schedule_tick_bad_end_time_logs_and_does_not_end(monkeypatch):
    _patch_schedule_zone(monkeypatch, "UTC")
    wall = dt.datetime(2026, 6, 15, 13, 0, 0, tzinfo=dt.timezone.utc)
    _patch_schedule_datetime(monkeypatch, wall)

    state: dict = {
        "classes": [
            {
                "id": "c1",
                "name": "Broken",
                "start_time": "2026-06-15T10:00:00",
                "end_time": "not-a-time",
            }
        ],
        "attendance": {
            **attendance.DEFAULT_ATTENDANCE,
            "active": True,
            "auto_from_class_id": "c1",
        },
    }
    logs: list[str] = []

    def load():
        return state

    def save(data: dict) -> None:
        snap = dict(data)
        state.clear()
        state.update(snap)

    schedule.schedule_tick(load, save, logs.append)

    assert state["attendance"]["active"] is True
    assert any("schedule_skip_end_bad_end_time" in ln for ln in logs)
