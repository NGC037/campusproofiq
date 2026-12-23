"""Unit tests for Phase 1.4: delivery crypto, CSV/XLSX parser, and outbox registry."""

from __future__ import annotations

import base64
import io
import os
import zipfile
from uuid import uuid4

import openpyxl
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import BadRequestError, ServiceUnavailableError
from app.services.delivery_crypto import (
    decrypt_delivery_secret,
    encrypt_delivery_secret,
    is_delivery_encryption_configured,
)
from app.services.email_delivery import SandboxEmailDeliveryProvider
from app.services.import_parser import parse_import_file, sanitize_filename
from app.services.outbox_relay import build_default_registry


def _make_key_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


def _make_xlsx(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_delivery_crypto_aes_gcm_roundtrip_and_aad_tamper_protection() -> None:
    key = _make_key_b64()
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        database_url=None,
        delivery_encryption_key=key,  # type: ignore[arg-type]
    )
    assert is_delivery_encryption_configured(settings) is True
    uid = uuid4()
    enc = encrypt_delivery_secret(
        settings,
        plaintext="super-secret-activation-token",
        purpose="account_activation",
        user_id=uid,
    )
    assert "super-secret-activation-token" not in enc.ciphertext_b64

    dec = decrypt_delivery_secret(
        settings,
        nonce_b64=enc.nonce_b64,
        ciphertext_b64=enc.ciphertext_b64,
        purpose="account_activation",
        user_id=uid,
        key_version=enc.key_version,
    )
    assert dec == "super-secret-activation-token"

    # Wrong user_id (AAD mismatch) must fail authentication
    with pytest.raises(ServiceUnavailableError, match="decrypt"):
        decrypt_delivery_secret(
            settings,
            nonce_b64=enc.nonce_b64,
            ciphertext_b64=enc.ciphertext_b64,
            purpose="account_activation",
            user_id=uuid4(),
            key_version=enc.key_version,
        )


def test_delivery_crypto_fails_safely_when_unconfigured() -> None:
    settings = Settings(_env_file=None, app_env="test", database_url=None)  # type: ignore[call-arg]
    assert is_delivery_encryption_configured(settings) is False
    with pytest.raises(ServiceUnavailableError, match="not configured"):
        encrypt_delivery_secret(
            settings,
            plaintext="token",
            purpose="account_activation",
            user_id=uuid4(),
        )


def test_delivery_key_validation_rejects_bad_length() -> None:
    short_key = base64.b64encode(b"too-short").decode("ascii")
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="test",
            delivery_encryption_key=short_key,  # type: ignore[arg-type]
        )


def test_csv_parsing_and_formula_injection_detection() -> None:
    csv_bytes = (
        b"full_name,email,phone,department_code,graduation_year,role_code\n"
        b"Asha Patil,asha@example.edu,+91 9876543210,CSE,2027,student\n"
        b"=cmd|'/C calc'!A0,evil@example.edu,,CSE,2027,student\n"
    )
    parsed = parse_import_file(
        filename="../../students.csv",
        content=csv_bytes,
        max_file_bytes=1024 * 1024,
        max_rows=100,
        max_uncompressed_bytes=5 * 1024 * 1024,
    )
    assert parsed.sanitized_filename == "students.csv"
    assert parsed.file_format == "csv"
    assert len(parsed.rows) == 2
    assert parsed.rows[0].formula_rejected_columns == ()
    assert parsed.rows[1].formula_rejected_columns == ("full_name",)


def test_xlsx_parsing_works_on_python_314() -> None:
    xlsx_bytes = _make_xlsx(
        [
            ["full_name", "email", "department_code", "role_code"],
            ["Vikram Rao", "vikram@example.edu", "IT", "student"],
        ]
    )
    parsed = parse_import_file(
        filename="cohort.xlsx",
        content=xlsx_bytes,
        max_file_bytes=1024 * 1024,
        max_rows=100,
        max_uncompressed_bytes=5 * 1024 * 1024,
    )
    assert parsed.file_format == "xlsx"
    assert len(parsed.rows) == 1
    assert parsed.rows[0].values["email"] == "vikram@example.edu"


@pytest.mark.parametrize("forbidden_col", ["password", "password_hash", "tenant_id", "token"])
def test_parser_rejects_forbidden_columns(forbidden_col: str) -> None:
    csv_bytes = f"full_name,email,{forbidden_col}\nTest User,t@example.edu,val\n".encode()
    with pytest.raises(BadRequestError, match="forbidden"):
        parse_import_file(
            filename="bad.csv",
            content=csv_bytes,
            max_file_bytes=1024 * 1024,
            max_rows=100,
            max_uncompressed_bytes=5 * 1024 * 1024,
        )


def test_parser_rejects_unknown_columns_oversized_and_macro_xlsx() -> None:
    with pytest.raises(BadRequestError, match="unexpected"):
        parse_import_file(
            filename="u.csv",
            content=b"full_name,email,evil_col\nA,a@b.com,x\n",
            max_file_bytes=1024 * 1024,
            max_rows=100,
            max_uncompressed_bytes=5 * 1024 * 1024,
        )

    # Oversized file
    with pytest.raises(BadRequestError, match="size"):
        parse_import_file(
            filename="big.csv",
            content=b"full_name,email\n" + b"A,a@b.com\n" * 200,
            max_file_bytes=100,
            max_rows=1000,
            max_uncompressed_bytes=5 * 1024 * 1024,
        )

    # Macro-enabled workbook rejected
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/vbaProject.bin", b"macro-bytes")
    with pytest.raises(BadRequestError, match="Macro"):
        parse_import_file(
            filename="macro.xlsx",
            content=buf.getvalue(),
            max_file_bytes=1024 * 1024,
            max_rows=100,
            max_uncompressed_bytes=5 * 1024 * 1024,
        )


def test_sanitize_filename_strips_traversal() -> None:
    assert sanitize_filename("..\\..\\evil/path/users.csv") == "users.csv"
    assert sanitize_filename("..") == "import.csv"


def test_default_outbox_registry_contains_provisioning_events() -> None:
    settings = Settings(_env_file=None, app_env="test", database_url=None)  # type: ignore[call-arg]
    registry = build_default_registry(settings, SandboxEmailDeliveryProvider(app_env="test"))
    assert "auth.activation_email.requested" in registry.registered_types
    assert "institution.user.provisioned" in registry.registered_types
    assert "institution.department.changed" in registry.registered_types
