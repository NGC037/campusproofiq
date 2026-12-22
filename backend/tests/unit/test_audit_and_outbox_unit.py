"""Unit tests for Phase 1.2 ORM models, audit hash chain, and outbox helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.core.logging import REDACTED
from app.db.base import Base
from app.db.models import (
    AuditEvent,
    RoleCode,
)
from app.db.models.audit import GENESIS_HASH
from app.services.audit_service import (
    build_chain_key,
    canonical_audit_payload,
    compute_event_hash,
    verify_event_sequence,
)
from app.services.outbox_service import compute_backoff_delay, sanitize_error_summary


def _make_event(
    *,
    chain_key: str,
    chain_seq: int,
    prev_hash: str,
    action: str = "test.action",
    metadata: dict[str, object] | None = None,
) -> AuditEvent:
    event_id = uuid4()
    ts = datetime(2026, 12, 23, 0, 0, chain_seq, tzinfo=UTC)
    meta = dict(metadata or {})
    canonical = canonical_audit_payload(
        event_id=event_id,
        chain_key=chain_key,
        chain_seq=chain_seq,
        actor_user_id=None,
        tenant_id=None,
        action=action,
        resource_type="test",
        resource_id="res-1",
        request_id="req-1",
        metadata_json=meta,
        occurred_at=ts,
        prev_hash=prev_hash,
    )
    return AuditEvent(
        id=event_id,
        chain_key=chain_key,
        chain_seq=chain_seq,
        actor_user_id=None,
        tenant_id=None,
        action=action,
        resource_type="test",
        resource_id="res-1",
        request_id="req-1",
        metadata_json=meta,
        occurred_at=ts,
        prev_hash=prev_hash,
        event_hash=compute_event_hash(canonical),
    )


def test_metadata_registers_all_phase12_tables_and_no_mfa_columns() -> None:
    expected = {
        "universities",
        "colleges",
        "departments",
        "roles",
        "users",
        "institutional_memberships",
        "role_assignments",
        "student_profiles",
        "audit_chain_heads",
        "audit_events",
        "outbox_events",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))
    user_cols = set(Base.metadata.tables["users"].columns.keys())
    assert not any(
        term in col.lower() for col in user_cols for term in ("mfa", "totp", "otp", "webauthn")
    )


def test_canonical_role_enum_contains_exactly_eight_approved_roles() -> None:
    assert len(RoleCode) == 8
    assert {r.value for r in RoleCode} == {
        "platform_support_admin",
        "university_admin",
        "college_admin",
        "tp_officer",
        "department_coordinator",
        "mentor",
        "student",
        "recruiter",
    }


def test_build_chain_key_scopes_platform_and_tenant() -> None:
    assert build_chain_key(None) == "platform"
    tid = uuid4()
    assert build_chain_key(tid) == f"tenant:{tid}"


def test_audit_hash_chain_verifies_valid_sequence() -> None:
    e1 = _make_event(chain_key="platform", chain_seq=1, prev_hash=GENESIS_HASH)
    e2 = _make_event(chain_key="platform", chain_seq=2, prev_hash=e1.event_hash)
    result = verify_event_sequence(
        "platform",
        [e1, e2],
        expected_head_seq=2,
        expected_head_hash=e2.event_hash,
    )
    assert result.valid is True
    assert result.checked_count == 2
    assert result.broken_at_seq is None


def test_audit_hash_chain_detects_modified_event() -> None:
    e1 = _make_event(chain_key="platform", chain_seq=1, prev_hash=GENESIS_HASH)
    e2 = _make_event(chain_key="platform", chain_seq=2, prev_hash=e1.event_hash)
    e2.action = "tampered.action"
    result = verify_event_sequence("platform", [e1, e2])
    assert result.valid is False
    assert result.broken_at_seq == 2
    assert "mismatch" in (result.reason or "").lower()


def test_audit_hash_chain_detects_missing_event() -> None:
    e1 = _make_event(chain_key="platform", chain_seq=1, prev_hash=GENESIS_HASH)
    e2 = _make_event(chain_key="platform", chain_seq=2, prev_hash=e1.event_hash)
    e3 = _make_event(chain_key="platform", chain_seq=3, prev_hash=e2.event_hash)
    result = verify_event_sequence("platform", [e1, e3])
    assert result.valid is False
    assert result.broken_at_seq == 3
    assert "gap" in (result.reason or "").lower()


def test_audit_hash_chain_detects_head_mismatch() -> None:
    e1 = _make_event(chain_key="platform", chain_seq=1, prev_hash=GENESIS_HASH)
    result = verify_event_sequence(
        "platform",
        [e1],
        expected_head_seq=2,
        expected_head_hash="f" * 64,
    )
    assert result.valid is False
    assert result.broken_at_seq == 2


def test_outbox_backoff_is_bounded_exponential() -> None:
    assert compute_backoff_delay(1, base_seconds=10, max_seconds=60) == timedelta(seconds=10)
    assert compute_backoff_delay(2, base_seconds=10, max_seconds=60) == timedelta(seconds=20)
    assert compute_backoff_delay(3, base_seconds=10, max_seconds=60) == timedelta(seconds=40)
    assert compute_backoff_delay(10, base_seconds=10, max_seconds=60) == timedelta(seconds=60)


def test_outbox_error_sanitization_redacts_and_truncates() -> None:
    raw = "postgres+psycopg://u:secretpw@db:5432/app " + ("x" * 700)
    cleaned = sanitize_error_summary(raw)
    assert "secretpw" not in cleaned
    assert REDACTED in cleaned
    assert len(cleaned) <= 500
