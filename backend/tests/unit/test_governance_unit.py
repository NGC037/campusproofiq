"""Pure governance validation and deterministic flag tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.core.errors import BadRequestError
from app.db.models.governance import ConfigurationDefinition, FeatureFlag
from app.services.governance_service import (
    evaluate_feature_flag,
    render_notification_template,
    validate_registered_value,
    validate_template_structure,
)


def _definition(**kwargs: object) -> ConfigurationDefinition:
    return ConfigurationDefinition(
        key="test.setting",
        data_type="integer",
        validation_schema={"minimum": 2, "maximum": 8},
        **kwargs,
    )


def test_registered_configuration_accepts_valid_integer() -> None:
    validate_registered_value(_definition(), 5)


@pytest.mark.parametrize("value", [True, 1, 9, "5"])
def test_registered_configuration_rejects_invalid_integer(value: object) -> None:
    with pytest.raises(BadRequestError):
        validate_registered_value(_definition(), value)


def test_template_uses_only_declared_scalar_variables() -> None:
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string", "maxLength": 20}},
        "required": ["name"],
        "additionalProperties": False,
    }
    validate_template_structure("Hello ${name}", schema)
    assert render_notification_template("Hello ${name}", schema, {"name": "Asha"}) == "Hello Asha"


@pytest.mark.parametrize(
    "template,values",
    [("Hi $unknown", {"name": "x"}), ("Hi ${name}", {"name": "x", "password": "x"})],
)
def test_template_rejects_undeclared_variables(template: str, values: dict[str, str]) -> None:
    schema = {"type": "object", "properties": {"name": {"type": "string"}}}
    with pytest.raises(BadRequestError):
        render_notification_template(template, schema, values)


def test_template_rejects_secret_variable_names() -> None:
    with pytest.raises(BadRequestError):
        validate_template_structure(
            "${activation_token}",
            {"type": "object", "properties": {"activation_token": {"type": "string"}}},
        )


def _flag(key: str, scope: str, scope_id: object, enabled: bool, **kwargs: object) -> FeatureFlag:
    values: dict[str, object] = {
        "key": key,
        "scope_type": scope,
        "scope_id": scope_id,
        "enabled": enabled,
        "kill_switch": False,
        "environments": [],
        "dependencies": [],
    }
    values.update(kwargs)
    return FeatureFlag(**values)


def _session_with_flags(flags: list[FeatureFlag]) -> AsyncMock:
    result = Mock()
    result.scalars.return_value = flags
    session = AsyncMock()
    session.execute.return_value = result
    return session


@pytest.mark.asyncio
async def test_feature_flag_platform_gate_cannot_be_overridden_by_tenant() -> None:
    tenant = uuid4()
    session = _session_with_flags(
        [_flag("reports", "platform", None, False), _flag("reports", "tenant", tenant, True)]
    )
    assert not await evaluate_feature_flag(
        session, key="reports", scopes={"tenant": tenant}, environment="test"
    )


@pytest.mark.asyncio
async def test_feature_flag_requires_dependencies_and_fails_closed_on_cycle() -> None:
    flags = [
        _flag("reports", "platform", None, True, dependencies=["export"]),
        _flag("export", "platform", None, True, dependencies=["reports"]),
    ]
    assert not await evaluate_feature_flag(
        _session_with_flags(flags), key="reports", scopes={}, environment="test"
    )


@pytest.mark.asyncio
async def test_feature_flag_checks_environment_and_time_window() -> None:
    now = datetime.now(UTC)
    flag = _flag(
        "reports",
        "platform",
        None,
        True,
        environments=["production"],
        starts_at=now - timedelta(seconds=2),
        ends_at=now + timedelta(seconds=2),
    )
    assert not await evaluate_feature_flag(
        _session_with_flags([flag]), key="reports", scopes={}, environment="test", now=now
    )
