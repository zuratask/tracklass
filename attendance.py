"""Attendance session state, baselines, and saved rows."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

import state_store

DEFAULT_ATTENDANCE = {
    "active": False,
    "started_at": None,
    "entry0": None,
    "exit0": None,
    "baseline_locked": False,
    "auto_from_class_id": None,
    "suppress_auto_until_iso": None,
    "schedule_tick_start": False,
}


def ensure_attendance(data: dict) -> dict:
    a = data.get("attendance")
    if not isinstance(a, dict):
        data["attendance"] = dict(DEFAULT_ATTENDANCE)
    else:
        for k, v in DEFAULT_ATTENDANCE.items():
            if k not in a:
                a[k] = v
        data["attendance"] = a
    return data


def class_id_exists(cur: dict, cid: str) -> bool:
    cid = str(cid).strip()
    if not cid:
        return False
    for c in cur.get("classes") or []:
        if str(c.get("id")) == cid:
            return True
    return False


def try_lock_baseline(cur: dict) -> None:
    att = cur.get("attendance")
    if not att or not att.get("active") or att.get("baseline_locked"):
        return
    if cur.get("entry") is None or cur.get("exit") is None:
        return
    att["entry0"] = cur["entry"]
    att["exit0"] = cur["exit"]
    att["baseline_locked"] = True


def class_attendance_display(st: dict) -> tuple[str, str, str]:
    """(present, arrived_session, departed_session) for the live class row only (not Room card)."""
    att = st.get("attendance") or {}
    e, x, s = st.get("entry"), st.get("exit"), st.get("stay")
    if not att.get("active"):
        return "—", "—", "—"
    present = "—" if s is None else str(s)
    if not att.get("baseline_locked"):
        return present, "…", "…"
    if e is None or x is None:
        return present, "—", "—"
    e0 = att.get("entry0")
    x0 = att.get("exit0")
    if e0 is None or x0 is None:
        return present, "—", "—"
    return present, str(max(0, int(e) - int(e0))), str(max(0, int(x) - int(x0)))


def attendance_start(
    load: Callable[[], dict],
    save: Callable[[dict], None],
    auto_class_id: str | None = None,
    *,
    from_scheduler: bool = False,
) -> None:
    cur = load()
    att = cur["attendance"]
    att["active"] = True
    att["started_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    att["baseline_locked"] = False
    att["entry0"] = None
    att["exit0"] = None
    att["schedule_tick_start"] = bool(from_scheduler)
    if auto_class_id:
        att["auto_from_class_id"] = str(auto_class_id)
    else:
        att["auto_from_class_id"] = None
        att["suppress_auto_until_iso"] = None
    if cur.get("entry") is not None and cur.get("exit") is not None:
        att["entry0"] = cur["entry"]
        att["exit0"] = cur["exit"]
        att["baseline_locked"] = True
    save(cur)


def attendance_end(load: Callable[[], dict], save: Callable[[dict], None]) -> None:
    cur = load()
    att = cur.get("attendance") or {}
    aid = att.get("auto_from_class_id")
    suppress_after: str | None = None
    class_name: str | None = None
    class_id_out: str | None = None
    if aid:
        for c in cur.get("classes") or []:
            if str(c.get("id")) == str(aid):
                class_id_out = str(aid)
                cn = str(c.get("name") or "").strip()
                class_name = cn or None
                et = c.get("end_time")
                if et:
                    suppress_after = str(et)[:120]
                break
    if att.get("active"):
        pr, arr, dep = class_attendance_display(cur)
        rec: dict = {
            "ended_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S UTC"
            ),
            "started_at": att.get("started_at"),
            "present": pr,
            "arrived": arr,
            "departed": dep,
            "attended": arr,
            "entry": cur.get("entry"),
            "exit": cur.get("exit"),
            "stay": cur.get("stay"),
            "auto_schedule": bool(aid),
        }
        if class_name:
            rec["class_name"] = class_name
        if class_id_out:
            rec["class_id"] = class_id_out
        state_store.append_attendance_record(rec)
    cur["attendance"] = dict(DEFAULT_ATTENDANCE)
    if suppress_after:
        cur["attendance"]["suppress_auto_until_iso"] = suppress_after
    save(cur)
