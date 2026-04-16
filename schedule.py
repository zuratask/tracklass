"""Class card wall-clock scheduling (auto start / end attendance)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import attendance
import config

SCHEDULE_TZ_ENV = config.SCHEDULE_TZ_ENV_KEY
SCHEDULE_INTERVAL_SEC = 15


def schedule_zone() -> ZoneInfo:
    """IANA zone for class card windows (default UTC). Set e.g. Europe/Dublin in systemd."""
    name = config.schedule_timezone_name()
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("UTC")


def clock_label() -> str:
    tz = schedule_zone()
    now = datetime.now(tz)
    return f"{now.strftime('%Y-%m-%d %H:%M:%S')} ({tz.key})"


def parse_class_time(s: str | None, tz: ZoneInfo) -> datetime | None:
    """Parse class card time as wall clock in tz (same idea as HTML datetime-local)."""
    if not s or not isinstance(s, str):
        return None
    s = s.strip()
    if len(s) == 16 and s[10] == "T":
        s = s + ":00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(tz)
    return dt.replace(tzinfo=tz)


def schedule_tick(
    load: Callable[[], dict],
    save: Callable[[dict], None],
    append_log: Callable[[str], None],
) -> None:
    """Auto Start class / End class from scheduled class cards (wall clock in SCHEDULE_TZ)."""
    tz = schedule_zone()
    now = datetime.now(tz)
    cur = load()
    att = cur.get("attendance") or {}
    changed = False

    sup = att.get("suppress_auto_until_iso")
    if sup:
        sdt = parse_class_time(sup, tz)
        if sdt and now >= sdt:
            att["suppress_auto_until_iso"] = None
            changed = True
    if changed:
        cur["attendance"] = att
        save(cur)
        cur = load()
        att = cur.get("attendance") or {}

    if att.get("active") and att.get("auto_from_class_id"):
        aid = att["auto_from_class_id"]
        found: dict | None = None
        for c in cur.get("classes") or []:
            if str(c.get("id")) == str(aid):
                found = c
                break
        if found:
            te = parse_class_time(found.get("end_time"), tz)
            if te and now >= te:
                append_log(
                    f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} "
                    f"schedule_auto_end class_id={aid}"
                )
                attendance.attendance_end(load, save)
            elif not te:
                append_log(
                    f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} "
                    f"schedule_skip_end_bad_end_time class_id={aid} end={found.get('end_time')!r}"
                )
                return
            else:
                return
        else:
            append_log(
                f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} "
                f"schedule_auto_end_missing_class class_id={aid}"
            )
            attendance.attendance_end(load, save)
        cur = load()
        att = cur.get("attendance") or {}
        if att.get("active"):
            return

    cur = load()
    att = cur.get("attendance") or {}
    now = datetime.now(tz)
    if att.get("active"):
        return

    if att.get("suppress_auto_until_iso"):
        sdt = parse_class_time(att["suppress_auto_until_iso"], tz)
        if sdt and now < sdt:
            return

    far = datetime(9999, 12, 31, tzinfo=tz)
    classes = list(cur.get("classes") or [])
    classes.sort(
        key=lambda c: (
            parse_class_time(c.get("start_time"), tz) or far,
            str(c.get("id") or ""),
        )
    )
    for c in classes:
        ts = parse_class_time(c.get("start_time"), tz)
        te = parse_class_time(c.get("end_time"), tz)
        if not ts or not te:
            continue
        if ts <= now < te:
            cid = str(c.get("id") or "")
            if cid:
                append_log(
                    f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} "
                    f"schedule_auto_start class_id={cid}"
                )
                attendance.attendance_start(load, save, cid, from_scheduler=True)
            break
