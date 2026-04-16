"""
In-memory sliding-window rate limits for POST /api/v1/auth/login only.

Counts failed authentication outcomes (``invalid_credentials``) per client IP
and per normalized email. Successful login clears both keys for that request.
Thread-safe for a future threaded server; stdlib HTTPServer is single-threaded.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Deque

import config

_lock = threading.Lock()
# key -> monotonic timestamps of recorded failures
_buckets: dict[str, Deque[float]] = {}


def _window_sec() -> float:
    return float(config.LOGIN_RATE_LIMIT_WINDOW_SEC)


def _max_ip() -> int:
    return int(config.LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP)


def _max_email() -> int:
    return int(config.LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL)


def _prune(dq: Deque[float], now: float, window: float) -> None:
    while dq and now - dq[0] > window:
        dq.popleft()


def _retry_after_seconds(dq: Deque[float], now: float, window: float, max_n: int) -> float:
    _prune(dq, now, window)
    if len(dq) < max_n:
        return 0.0
    return max(0.0, dq[0] + window - now)


def _get_deque(key: str) -> Deque[float]:
    dq = _buckets.get(key)
    if dq is None:
        dq = deque()
        _buckets[key] = dq
    return dq


def check_login_blocked(client_ip: str | None, email: str | None) -> int | None:
    """
    Return minimum whole seconds to wait before retrying if limited, else ``None``.

    Blocked when **either** the IP bucket or the email bucket (if present) has
    ``>=`` its configured max failures inside the sliding window.
    """
    window = _window_sec()
    now = time.monotonic()
    max_ip, max_em = _max_ip(), _max_email()
    if max_ip <= 0 and max_em <= 0:
        return None

    with _lock:
        retries: list[float] = []
        if max_ip > 0 and client_ip:
            r = _retry_after_seconds(_get_deque(f"ip:{client_ip}"), now, window, max_ip)
            if r > 0:
                retries.append(r)
        if max_em > 0 and email:
            r = _retry_after_seconds(_get_deque(f"email:{email}"), now, window, max_em)
            if r > 0:
                retries.append(r)
        if not retries:
            return None
        return int(max(1, math.ceil(max(retries))))


def record_login_failure(client_ip: str | None, email: str | None) -> None:
    """Record one failed login (wrong password / unknown user / inactive)."""
    window = _window_sec()
    now = time.monotonic()
    max_ip, max_em = _max_ip(), _max_email()

    with _lock:
        if max_ip > 0 and client_ip:
            dq = _get_deque(f"ip:{client_ip}")
            _prune(dq, now, window)
            dq.append(now)
        if max_em > 0 and email:
            dq = _get_deque(f"email:{email}")
            _prune(dq, now, window)
            dq.append(now)


def clear_login_attempts(client_ip: str | None, email: str | None) -> None:
    """Drop recorded failures after a successful login (IP + email)."""
    with _lock:
        if client_ip:
            _buckets.pop(f"ip:{client_ip}", None)
        if email:
            _buckets.pop(f"email:{email}", None)


def reset_for_tests() -> None:
    """Clear all buckets (tests only)."""
    with _lock:
        _buckets.clear()
