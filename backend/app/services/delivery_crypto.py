"""AES-256-GCM authenticated encryption for short-lived outbox delivery secrets.

Prevents raw activation tokens from ever being stored in plaintext inside
PostgreSQL, outbox payloads, audit logs, or application logs.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError

_NONCE_BYTES = 12  # NIST recommended 96-bit GCM nonce


@dataclass(frozen=True, slots=True)
class EncryptedDeliveryMaterial:
    key_version: str
    nonce_b64: str
    ciphertext_b64: str


def _build_aad(*, purpose: str, user_id: UUID, key_version: str) -> bytes:
    return f"{purpose}|{user_id}|{key_version}".encode()


def _load_key_bytes(settings: Settings) -> bytes:
    if settings.delivery_encryption_key is None:
        raise ServiceUnavailableError(
            "Delivery encryption key is not configured.",
            code="DELIVERY_ENCRYPTION_UNCONFIGURED",
        )
    key = base64.b64decode(settings.delivery_encryption_key.get_secret_value(), validate=True)
    if len(key) != 32:
        raise ServiceUnavailableError(
            "Delivery encryption key configuration is invalid.",
            code="DELIVERY_ENCRYPTION_INVALID",
        )
    return key


def is_delivery_encryption_configured(settings: Settings) -> bool:
    """Return True when a valid 32-byte AES-256 key is configured."""
    return settings.delivery_encryption_key is not None


def encrypt_delivery_secret(
    settings: Settings,
    *,
    plaintext: str,
    purpose: str,
    user_id: UUID,
) -> EncryptedDeliveryMaterial:
    """Encrypt a short-lived delivery secret with AES-256-GCM and AAD binding."""
    key = _load_key_bytes(settings)
    key_version = settings.delivery_encryption_key_version
    nonce = os.urandom(_NONCE_BYTES)
    aad = _build_aad(purpose=purpose, user_id=user_id, key_version=key_version)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad)
    return EncryptedDeliveryMaterial(
        key_version=key_version,
        nonce_b64=base64.b64encode(nonce).decode("ascii"),
        ciphertext_b64=base64.b64encode(ciphertext).decode("ascii"),
    )


def decrypt_delivery_secret(
    settings: Settings,
    *,
    nonce_b64: str,
    ciphertext_b64: str,
    purpose: str,
    user_id: UUID,
    key_version: str,
) -> str:
    """Decrypt and authenticate a delivery secret; fails cleanly on tamper/mismatch."""
    key = _load_key_bytes(settings)
    try:
        nonce = base64.b64decode(nonce_b64, validate=True)
        ciphertext = base64.b64decode(ciphertext_b64, validate=True)
        aad = _build_aad(purpose=purpose, user_id=user_id, key_version=key_version)
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
        return plaintext.decode("utf-8")
    except (ValueError, InvalidTag, UnicodeDecodeError) as exc:
        raise ServiceUnavailableError(
            "Unable to decrypt delivery material.",
            code="DELIVERY_DECRYPTION_FAILED",
        ) from exc
