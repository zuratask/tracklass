"""Central configuration: paths, listen bind, schedule timezone (env overrides, safe defaults)."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

# --- Default data directory (historical deployment) ---
_DEFAULT_DATA_DIR = Path("/opt/gv-receiver")

# --- Env variable names (documented for systemd / operators) ---
ENV_STATE_PATH = "GV_RECEIVER_STATE_PATH"
ENV_POST_LOG_PATH = "GV_RECEIVER_POST_LOG_PATH"
ENV_ATTENDANCE_LOG_PATH = "GV_RECEIVER_ATTENDANCE_LOG_PATH"
ENV_LISTEN = "GV_RECEIVER_LISTEN"
ENV_PORT = "GV_RECEIVER_PORT"
SCHEDULE_TZ_ENV_KEY = "GV_RECEIVER_SCHEDULE_TZ"
ENV_MUTATION_TOKEN = "GV_RECEIVER_MUTATION_TOKEN"
ENV_AUTH_DB_PATH = "GV_RECEIVER_AUTH_DB_PATH"
ENV_ACCESS_TOKEN_TTL_SEC = "GV_RECEIVER_ACCESS_TOKEN_TTL_SEC"
ENV_REFRESH_TOKEN_TTL_SEC = "GV_RECEIVER_REFRESH_TOKEN_TTL_SEC"
ENV_LOGIN_RATE_LIMIT_WINDOW_SEC = "GV_RECEIVER_LOGIN_RATE_LIMIT_WINDOW_SEC"
ENV_LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP = "GV_RECEIVER_LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP"
ENV_LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL = (
    "GV_RECEIVER_LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL"
)

# POST body limits (bytes)
MAX_CLASS_POST_BYTES = 65536
MAX_ALARM_POST_BYTES = 32 * 1024 * 1024
MAX_AUTH_LOGIN_POST_BYTES = 8192


def _path_or_default(env_key: str, default_relative: str) -> str:
    override = os.environ.get(env_key, "").strip()
    if override:
        return str(Path(override).expanduser().resolve())
    return str((_DEFAULT_DATA_DIR / default_relative).resolve())


STATE_PATH: str = _path_or_default(ENV_STATE_PATH, "state.json")
POST_LOG_PATH: str = _path_or_default(ENV_POST_LOG_PATH, "post.log")
ATTENDANCE_LOG_PATH: str = _path_or_default(ENV_ATTENDANCE_LOG_PATH, "attendance_log.jsonl")
AUTH_DB_PATH: str = _path_or_default(ENV_AUTH_DB_PATH, "auth.db")


def _int_env(key: str, default: int) -> int:
    raw = (os.environ.get(key) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# Opaque bearer token lifetimes (seconds) for POST /api/v1/auth/login.
ACCESS_TOKEN_TTL_SEC: int = _int_env(ENV_ACCESS_TOKEN_TTL_SEC, 900)
REFRESH_TOKEN_TTL_SEC: int = _int_env(ENV_REFRESH_TOKEN_TTL_SEC, 30 * 24 * 3600)

# Login brute-force throttling (in-memory; POST /api/v1/auth/login only).
# Counts failed outcomes (invalid_credentials). Set max to 0 to disable that bucket.
LOGIN_RATE_LIMIT_WINDOW_SEC: int = _int_env(ENV_LOGIN_RATE_LIMIT_WINDOW_SEC, 900)
LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP: int = _int_env(
    ENV_LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP, 25
)
LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL: int = _int_env(
    ENV_LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL, 10
)


def _listen_host() -> str:
    return (os.environ.get(ENV_LISTEN) or "127.0.0.1").strip() or "127.0.0.1"


def _listen_port() -> int:
    try:
        return int((os.environ.get(ENV_PORT) or "8765").strip())
    except ValueError:
        return 8765


LISTEN: str = _listen_host()
PORT: int = _listen_port()


def schedule_timezone_name() -> str:
    """IANA zone name for class cards (invalid values handled in schedule.schedule_zone)."""
    return (os.environ.get(SCHEDULE_TZ_ENV_KEY) or "UTC").strip() or "UTC"


MUTATION_TOKEN: str = os.environ.get(ENV_MUTATION_TOKEN, "").strip()


def mutation_token_required() -> bool:
    """When True, mutating JSON POSTs (/api/class, /api/attendance) require X-GV-Receiver-Mutation-Token."""
    return bool(MUTATION_TOKEN)


def verify_mutation_token(header_value: str | None) -> bool:
    if not MUTATION_TOKEN:
        return True
    if header_value is None:
        return False
    if len(header_value) != len(MUTATION_TOKEN):
        return False
    return secrets.compare_digest(header_value, MUTATION_TOKEN)
