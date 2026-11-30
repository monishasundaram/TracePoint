from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()  # Argon2id

# Small built-in list. A larger list can be loaded from a file later.
_COMMON = frozenset({
    "password", "password1", "password123", "123456789012", "qwertyuiop12",
    "letmein12345", "welcome12345", "admin1234567", "iloveyou1234", "changeme1234",
    "passw0rd1234", "administrator", "investigator", "tracepoint123", "tracepoint1234",
    "qwerty123456", "abc123456789", "111111111111", "000000000000", "123456123456",
})

MIN_LENGTH = 12
MAX_LENGTH = 128


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def validate_password_policy(password: str, email: str | None = None) -> list[str]:
    """Returns a list of human-readable problems; empty list means acceptable."""
    problems: list[str] = []
    if len(password) < MIN_LENGTH:
        problems.append(f"must be at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        problems.append(f"must be at most {MAX_LENGTH} characters")
    if len(set(password)) < 5:
        problems.append("must contain at least 5 different characters")
    if password.lower() in _COMMON:
        problems.append("is too common")
    if email:
        lowered = password.lower()
        local = email.split("@", 1)[0].lower()
        if lowered == email.lower() or (len(local) >= 4 and lowered == local):
            problems.append("must not be the same as your email")
    return problems