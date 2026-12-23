"""Argon2id password hashing, verification, rehash checks, and policy validation."""

from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings
from app.core.errors import BadRequestError

# Compact offline blocklist of widely abused/common passwords (no external API).
_COMMON_PASSWORDS: frozenset[str] = frozenset(
    {
        "password",
        "password1",
        "password123",
        "password1234",
        "1234567890",
        "12345678901",
        "123456789012",
        "qwerty12345",
        "qwertyuiop",
        "letmein1234",
        "welcome1234",
        "admin12345",
        "admin123456",
        "changeme123",
        "iloveyou123",
        "campusproof",
        "campusproof123",
        "college1234",
        "student1234",
        "p@ssword123",
        "passw0rd123",
        "abc12345678",
        "monkey12345",
        "dragon12345",
        "master12345",
        "sunshine123",
        "football123",
    }
)


class PasswordService:
    """Dedicated Argon2id password service with configurable cost parameters."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._hasher = PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_cost_kib,
            parallelism=settings.argon2_parallelism,
            type=Type.ID,
        )

    def validate_policy(self, password: str, *, email: str | None = None) -> None:
        """Validate length, composition sanity, and common-password rejection."""
        min_len = self._settings.password_min_length
        max_len = self._settings.password_max_length
        if len(password) < min_len:
            raise BadRequestError(
                f"Password must be at least {min_len} characters long.",
                details={"field": "password", "rule": "min_length"},
            )
        if len(password) > max_len:
            raise BadRequestError(
                f"Password must not exceed {max_len} characters.",
                details={"field": "password", "rule": "max_length"},
            )
        if password.strip() != password:
            raise BadRequestError(
                "Password must not start or end with whitespace.",
                details={"field": "password", "rule": "no_edge_whitespace"},
            )
        lowered = password.lower()
        if lowered in _COMMON_PASSWORDS:
            raise BadRequestError(
                "This password is too common. Choose a stronger password.",
                details={"field": "password", "rule": "common_password"},
            )
        if len(set(password)) < 4:
            raise BadRequestError(
                "Password must contain greater character variety.",
                details={"field": "password", "rule": "character_variety"},
            )
        if email:
            local_part = email.split("@", 1)[0].strip().lower()
            if len(local_part) >= 4 and local_part in lowered:
                raise BadRequestError(
                    "Password must not contain your email username.",
                    details={"field": "password", "rule": "contains_email"},
                )

    def hash_password(self, password: str) -> str:
        """Hash a plaintext password using Argon2id."""
        return self._hasher.hash(password)

    def verify_password(self, password_hash: str | None, password: str) -> bool:
        """Constant-time Argon2id verification; never raises on bad hashes."""
        if not password_hash:
            return False
        try:
            return self._hasher.verify(password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        """Return True when stored hash parameters lag current configuration."""
        try:
            return self._hasher.check_needs_rehash(password_hash)
        except InvalidHashError:
            return False
