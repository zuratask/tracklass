"""Password hashing helpers."""

from __future__ import annotations

import auth_password


def test_hash_and_verify_roundtrip():
    h = auth_password.hash_password("correct horse battery staple")
    assert auth_password.verify_password("correct horse battery staple", h)
    assert not auth_password.verify_password("wrong", h)


def test_verify_rejects_malformed_stored():
    assert not auth_password.verify_password("x", "not$valid$hash")
    assert not auth_password.verify_password("x", "")
