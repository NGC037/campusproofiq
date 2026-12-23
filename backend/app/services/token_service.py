"""Cryptographically secure opaque token generation and hashing utilities."""

from __future__ import annotations

import hashlib
import hmac
import secrets

_DEFAULT_ENTROPY_BYTES = 32  # 256 bits of CSPRNG entropy


def generate_opaque_token(num_bytes: int = _DEFAULT_ENTROPY_BYTES) -> str:
    """Return a URL-safe random opaque token (never stored raw in DB)."""
    return secrets.token_urlsafe(num_bytes)


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest (64 chars) of an opaque token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, expected_hash: str) -> bool:
    """Constant-time verification of a raw token against its stored hash."""
    computed = hash_token(raw_token)
    return hmac.compare_digest(computed, expected_hash)
