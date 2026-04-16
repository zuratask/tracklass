"""Password hashing (stdlib scrypt only — no extra dependencies)."""
from __future__ import annotations

import hashlib
import secrets


_VERSION = "1"
_N = 1 << 14
_R = 8
_P = 1
_DKLEN = 32


def hash_password(plain: str) -> str:
    """Return a stored password string (never log or return after storage)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        plain.encode("utf-8"),
        salt=salt,
        n=_N,
        r=_R,
        p=_P,
        dklen=_DKLEN,
    )
    return f"{_VERSION}${salt.hex()}${dk.hex()}"


def verify_password(plain: str, stored: str) -> bool:
    """Constant-time enough for length-matched components; scrypt dominates timing."""
    try:
        parts = stored.split("$")
        if len(parts) != 3 or parts[0] != _VERSION:
            return False
        salt = bytes.fromhex(parts[1])
        want = bytes.fromhex(parts[2])
    except (ValueError, TypeError):
        return False
    if len(want) != _DKLEN:
        return False
    dk = hashlib.scrypt(
        plain.encode("utf-8"),
        salt=salt,
        n=_N,
        r=_R,
        p=_P,
        dklen=_DKLEN,
    )
    return secrets.compare_digest(dk, want)
