"""Persistence: state.json (locked read/write, atomic replace), post.log, attendance_log.jsonl."""
from __future__ import annotations

import json
import os
import threading

import config

STATE_PATH = config.STATE_PATH
LOG_PATH = config.POST_LOG_PATH
ATTENDANCE_LOG_PATH = config.ATTENDANCE_LOG_PATH

_state_lock = threading.RLock()


def read_state_json() -> dict | None:
    """Read and parse state.json under lock. Returns None if the file is missing (OSError)."""
    with _state_lock:
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                return json.load(f)
        except OSError:
            return None


def write_state_json(data: dict) -> None:
    """Write state.json under the same lock as reads; replace via temp file + os.replace."""
    with _state_lock:
        tmp_path = STATE_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, STATE_PATH)


def append_post_log(line: str) -> None:
    line = line.replace("\r", " ").replace("\n", " ")[:8192]
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def append_attendance_record(rec: dict) -> None:
    line = json.dumps(rec, ensure_ascii=True) + "\n"
    try:
        with open(ATTENDANCE_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def read_attendance_history(limit: int = 25) -> list[dict]:
    try:
        with open(ATTENDANCE_LOG_PATH, encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []
    rows: list[dict] = []
    for ln in lines[-limit:]:
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    rows.reverse()
    return rows


def touch_attendance_log() -> None:
    try:
        with open(ATTENDANCE_LOG_PATH, "a", encoding="utf-8"):
            pass
    except OSError:
        pass
