"""Password hashing (Argon2id) + opaque session tokens."""

import hashlib
import secrets

from argon2 import PasswordHasher

_hasher = PasswordHasher()  # argon2id is the default
# Synthetic hash verified for unknown usernames so login latency does not
# reveal whether an account exists.
_DUMMY_PASSWORD_HASH = _hasher.hash("charsooq-unknown-user-placeholder")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except Exception:
        # argon2 signals failure version-dependently (VerifyMismatchError,
        # InvalidHashError, even KeyError on garbage input) — every failure
        # mode must fail closed, never surface as a 500 on login.
        return False


def verify_password_or_dummy(password_hash: str | None, password: str) -> bool:
    """Verify a known hash, or spend the same hashing work for a missing user."""
    if password_hash is None:
        verify_password(_DUMMY_PASSWORD_HASH, password)
        return False
    return verify_password(password_hash, password)


def new_session_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
