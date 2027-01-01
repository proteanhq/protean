# --8<-- [start:aggregate]
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Domain, Event, apply
from protean.fields import auto
from protean.utils.globals import current_domain

compliance = Domain(name="Compliance")


class VerificationStatus(Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    SUSPENDED = "suspended"


type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    holder_name: str
    email: str


class IdentityVerified(Event, part_of="Account"):
    account_id: AccountId
    verification_level: str
    verified_at: datetime
    verified_by: str


class TransactionLimitChanged(Event, part_of="Account"):
    account_id: AccountId
    previous_limit: float
    new_limit: float
    reason: str


class AccountSuspended(Event, part_of="Account"):
    account_id: AccountId
    reason: str
    suspended_at: datetime


class Account(Aggregate, event_sourced=True):
    account_id: AccountId = auto(identifier=True)
    holder_name: str | None = None
    email: str | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    verification_level: str | None = None
    verified_at: datetime | None = None
    verified_by: str | None = None
    daily_transaction_limit: float = 1000.00
    status: str = "active"
    suspended_at: datetime | None = None
    suspension_reason: str | None = None

    @classmethod
    def open(cls, account_id: str, holder_name: str, email: str) -> Account:
        account = cls(account_id=account_id)
        account.raise_(
            AccountOpened(
                account_id=account_id,
                holder_name=holder_name,
                email=email,
            )
        )
        return account

    def verify_identity(self, level: str, verifier: str) -> None:
        self.raise_(
            IdentityVerified(
                account_id=self.account_id,
                verification_level=level,
                verified_at=datetime.now(UTC),
                verified_by=verifier,
            )
        )

    def change_transaction_limit(self, new_limit: float, reason: str) -> None:
        self.raise_(
            TransactionLimitChanged(
                account_id=self.account_id,
                previous_limit=self.daily_transaction_limit,
                new_limit=new_limit,
                reason=reason,
            )
        )

    def suspend(self, reason: str) -> None:
        self.raise_(
            AccountSuspended(
                account_id=self.account_id,
                reason=reason,
                suspended_at=datetime.now(UTC),
            )
        )

    # --- @apply handlers for event sourcing ---

    @apply
    def on_opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.holder_name = event.holder_name
        self.email = event.email
        self.verification_status = VerificationStatus.UNVERIFIED
        self.daily_transaction_limit = 1000.00
        self.status = "active"

    @apply
    def on_identity_verified(self, event: IdentityVerified) -> None:
        self.verification_status = VerificationStatus.VERIFIED
        self.verification_level = event.verification_level
        self.verified_at = event.verified_at
        self.verified_by = event.verified_by

    @apply
    def on_transaction_limit_changed(self, event: TransactionLimitChanged) -> None:
        self.daily_transaction_limit = event.new_limit

    @apply
    def on_suspended(self, event: AccountSuspended) -> None:
        self.status = "suspended"
        self.verification_status = VerificationStatus.SUSPENDED
        self.suspended_at = event.suspended_at
        self.suspension_reason = event.reason


# --8<-- [end:aggregate]


def record_account_history(account_id: str = "acct-1001") -> None:
    repo = current_domain.repository_for(Account)

    # v0: opened, v1: verified
    account = Account.open(account_id, "Jane Doe", "jane@example.com")
    account.verify_identity("full", verifier="kyc-team")
    repo.add(account)

    # v2 and v3: the limit is raised twice
    account = repo.get(account_id)
    account.change_transaction_limit(50_000.00, reason="Business account")
    account.change_transaction_limit(100_000.00, reason="Annual review")
    repo.add(account)

    # v4: suspended
    account = repo.get(account_id)
    account.suspend(reason="Suspicious activity")
    repo.add(account)


# --8<-- [start:restore]
from typing import cast

from protean import EventSourcedRepository


# Correct: model the reversal as a new event
def restore_transaction_limit(account_id: str, version: int) -> None:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    # Read the historical state to learn what the limit was
    old_account = repo.get(account_id, at_version=version)
    old_limit = old_account.daily_transaction_limit

    # Apply the reversal to the current aggregate
    current_account = repo.get(account_id)
    current_account.change_transaction_limit(
        old_limit, reason=f"Restored to version {version} limit"
    )
    repo.add(current_account)


# --8<-- [end:restore]

compliance.init()
