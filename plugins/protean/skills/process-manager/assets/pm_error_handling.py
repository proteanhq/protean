"""Log a process manager's failures with a custom ``handle_error``.

Usage:
    from pm_error_handling import OnboardingPM, domain

    domain.init(traverse=False)
    with domain.domain_context():
        pm = OnboardingPM(account_id="ACC-001", status="new")
"""

import logging

from protean import Domain, handle
from protean.fields import Identifier, String

domain = Domain(__file__, "onboarding")

logger = logging.getLogger(__name__)


@domain.event(part_of="Account")
class AccountCreated:
    """A user account was created."""

    account_id: Identifier(required=True)
    email: String(required=True)


@domain.event(part_of="Account")
class EmailVerified:
    """A user verified their email address."""

    account_id: Identifier(required=True)


@domain.aggregate
class Account:
    """A user's account."""

    email: String(required=True)
    status: String(default="pending")


@domain.process_manager(stream_categories=["onboarding::account"])
class OnboardingPM:
    """The onboarding of one new user."""

    account_id: Identifier()
    status: String(default="new")

    @handle(AccountCreated, start=True, correlate="account_id")
    def on_account_created(self, event: AccountCreated) -> None:
        self.account_id = event.account_id
        self.status = "awaiting_verification"

    @handle(EmailVerified, correlate="account_id", end=True)
    def on_email_verified(self, event: EmailVerified) -> None:
        self.status = "verified"

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        """Log the exception from a failed handler.

        Args:
            exc: The exception the handler raised.
            message: The event message the handler was processing.
        """
        logger.error(
            "Onboarding PM event processing failed: %s (type: %s)",
            str(exc),
            type(exc).__name__,
        )
