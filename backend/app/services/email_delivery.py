"""Provider-abstracted email delivery for activation & password reset tokens.

No paid external email provider is wired in Phase 1.3. The development sandbox
adapter captures messages in-memory for tests and emits metadata-only logs in
non-production environments (raw tokens are NEVER written to production logs).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DeliveryMessage:
    recipient_email: str
    purpose: str  # "account_activation" | "password_reset"
    raw_token: str
    expires_in_seconds: int


class EmailDeliveryProvider(Protocol):
    """Abstract interface for transactional auth email delivery."""

    async def send_auth_token(self, message: DeliveryMessage) -> None:
        """Deliver a single-use activation or password-reset token."""


@dataclass
class SandboxEmailDeliveryProvider:
    """Safe non-production delivery adapter without external API dependencies."""

    app_env: str = "development"
    capture_messages: bool = False
    _outbox: list[DeliveryMessage] = field(default_factory=list, repr=False)

    @property
    def sent_messages(self) -> tuple[DeliveryMessage, ...]:
        """Expose captured messages strictly for automated tests."""
        return tuple(self._outbox)

    async def send_auth_token(self, message: DeliveryMessage) -> None:
        if self.capture_messages:
            self._outbox.append(message)
        # NEVER emit raw tokens or full recipient addresses in logs.
        logger.info(
            "auth_email_sandbox_dispatched",
            extra={
                "purpose": message.purpose,
                "expires_in_seconds": message.expires_in_seconds,
                "provider": "sandbox",
                "app_env": self.app_env,
            },
        )
