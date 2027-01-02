# Temporal Queries for Audit, Debugging, and Compliance

## The Problem

Event-sourced systems store the complete history of every aggregate as an ordered sequence of events. This history is one of the main reasons teams choose event sourcing. In theory, you can answer questions like "what was this account's balance when the fraudulent transaction occurred?" or "what did this customer's profile look like when we approved the loan?"

In practice, teams rarely build tools that use this history. When an incident investigation, compliance audit, or customer support case requires reconstructing past state, engineers fall back to ad-hoc approaches:

```
# fragment
# Ad-hoc approach: manually read and replay events
from protean.utils.globals import current_domain


def investigate_account_state(account_id: str, target_version: int):
    """Quick-and-dirty reconstruction for an incident investigation."""
    store = current_domain.event_store
    messages = store.read(f"account-{account_id}")

    state = {}
    for i, message in enumerate(messages):
        if i > target_version:
            break
        state.update(message.data)

    return state
```

This approach has several problems:

- **Bypasses the domain model**: The reconstruction logic does not use the aggregate's `@apply` handlers, so it misses computed fields, derived state, and business rules.
- **Duplicates reconstruction logic**: Every investigation requires writing new replay code that is subtly different and never tested.
- **Produces mutable objects**: Nothing prevents accidentally persisting changes to a historical snapshot, corrupting the event stream.
- **Cannot be exposed safely**: Customer support and compliance teams need self-service access, but ad-hoc scripts require engineering time.

The underlying problem: **the event store contains complete history, but the application has no API for querying it.**

______________________________________________________________________

## The Pattern

Use the event-sourced repository's `at_version` and `as_of` parameters as **ordinary query operations**. These are not debugging utilities; they are API parameters that reconstruct aggregate state at a specific point in history.

Two temporal dimensions are supported:

- **`at_version=N`** reconstructs the aggregate after the Nth event (0-indexed). Version 0 is the state after the first event. This is useful when you know the exact event position, for example, "show me the account state before the suspicious transaction at version 47."
- **`as_of=datetime`** reconstructs the aggregate as of a point in time. Only events written on or before the timestamp are applied. This is useful for calendar-based queries, for example, "show me the account state as of the end-of-quarter reporting date."

The returned aggregate is **read-only**. Protean marks it with `_is_temporal=True`, and any attempt to call `raise_()` on it raises `IncorrectUsageError`. This makes temporal aggregates safe to expose through API endpoints, customer support tools, and compliance dashboards without risk of accidental mutation.

Key behaviors:

1. **Identity map bypass**: A temporal query [never returns the Unit of Work's cached instance](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#past-states).
1. **Snapshot awareness**: A temporal query reads a snapshot [only when it gives the correct historical state](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#past-states).
1. **Mutual exclusivity**: One call takes [either `at_version` or `as_of`](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#load-an-aggregate-at-a-time).

Design temporal query endpoints for three categories of consumers:

- **Compliance audits**: "Show me this customer's KYC status as of the date we approved the transaction."
- **Customer support**: "What was this order's state when the customer called to complain?"
- **Incident investigation**: "Reconstruct this account at version 47 to determine what changed between versions 46 and 48."

______________________________________________________________________

## Applying the Pattern

[Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md) gives the steps:

- **Event position:** Use `at_version` in [Load an aggregate at a version](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#load-an-aggregate-at-a-version).
- **Calendar time:** Use `as_of`, and compare a past state with the current one, in [Load an aggregate at a time](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#load-an-aggregate-at-a-time).
- **Writes:** Load the latest version before a change in [Change the latest version instead of a past one](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#read-only-aggregates).
- **Service:** Give audit and support teams one class to call in [Write an application service for past states](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#write-an-application-service-for-past-states).
- **API:** Let those teams run the queries without an engineer in [Serve past states from an API](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#serve-past-states-from-an-api).

### The event-sourced aggregate

This `Account` aggregate of a financial compliance domain tracks identity verification and transaction limits. The last example in [Using temporal data for writes](#using-temporal-data-for-writes) changes it:

```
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
```

______________________________________________________________________

## Anti-Patterns

### Building custom replay logic

```
# fragment
# Anti-pattern: hand-rolled event replay
def get_account_at_version(account_id: str, version: int) -> dict:
    store = current_domain.event_store
    messages = store.read(f"account-{account_id}")

    state = {}
    for i, message in enumerate(messages):
        if i > version:
            break
        state.update(message.data)

    return state
```

This bypasses the aggregate's `@apply` handlers, ignores snapshots, skips validation, and returns a mutable dictionary instead of a proper domain object. Use the repository's `at_version` parameter instead:

```
# fragment
account = repo.get(account_id, at_version=version)
```

### Querying the event store directly for point-in-time state

```
# fragment
# Anti-pattern: reading raw events and filtering by timestamp
def get_account_as_of(account_id: str, cutoff: datetime) -> dict:
    store = current_domain.event_store
    messages = store.read(f"account-{account_id}")

    state = {}
    for message in messages:
        if message.metadata.headers.time > cutoff:
            break
        state.update(message.data)

    return state
```

This code repeats the timestamp comparison and event filtering that the event store performs internally. Use the repository instead:

```
# fragment
account = repo.get(account_id, as_of=cutoff)
```

### Using temporal data for writes

```
# fragment
# Anti-pattern: loading a historical version and trying to modify it
def rollback_account(account_id: str, version: int) -> None:
    repo = current_domain.repository_for(Account)
    old_account = repo.get(account_id, at_version=version)
    repo.add(old_account)  # Saves nothing: the old state has no new events
```

Temporal aggregates are read-only at the domain level, because `raise_()` rejects new events on them. If you need to "undo" a change, model the reversal as an explicit domain operation on the **current** aggregate:

```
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
```

______________________________________________________________________

## Summary

| Capability                   | API                                          | Description                                  |
| ---------------------------- | -------------------------------------------- | -------------------------------------------- |
| Version-based reconstruction | `repo.get(id, at_version=N)`                 | State after the Nth event (0-indexed)        |
| Time-based reconstruction    | `repo.get(id, as_of=datetime)`               | State as of a specific timestamp             |
| Read-only guarantee          | `_is_temporal=True`                          | `raise_()` raises `IncorrectUsageError`      |
| Identity map bypass          | Automatic                                    | Temporal queries never return cached objects |
| Snapshot awareness           | `at_version`, and `as_of` on a pruned stream | Uses snapshots when version \<= requested    |
| Mutual exclusivity           | Enforced                                     | Cannot combine `at_version` and `as_of`      |

| Use case                     | Recommended parameter   | Example                                  |
| ---------------------------- | ----------------------- | ---------------------------------------- |
| Investigate a specific event | `at_version`            | "Show state before event 47"             |
| Regulatory reporting         | `as_of`                 | "Account state at quarter end"           |
| Customer support             | `as_of`                 | "State when customer called at 3:14 PM"  |
| Version comparison           | Two `at_version` calls  | "What changed between versions 5 and 8?" |
| Incident forensics           | `at_version` or `as_of` | "Reconstruct the timeline of changes"    |

| Principle                                | Practice                                                    |
| ---------------------------------------- | ----------------------------------------------------------- |
| Temporal queries are ordinary operations | Use repository parameters, not custom replay                |
| Historical aggregates are read-only      | Never persist or mutate temporal objects                    |
| Model reversals as new events            | Load old state for reference, apply changes to current      |
| Expose temporal queries to consumers     | Build API endpoints for audit, support, compliance          |
| Use the right temporal dimension         | `at_version` for event positions, `as_of` for calendar time |

______________________________________________________________________

Related reading

**Concepts:**

- [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md): Deriving state from event replay.

**Guides:**

- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): How to use at_version and as_of.
- [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md): Inspect event streams and aggregate history.
