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

1. **Identity map bypass**: Temporal queries always bypass the Unit of Work's identity map. Loading the same aggregate at version 5 and version 10 in the same transaction returns two distinct objects.
1. **Snapshot awareness**: `at_version` uses existing snapshots when the snapshot version is at or below the requested version. On a stream that holds every position from 0, `as_of` skips snapshots and replays from position 0. On a stream that [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) has trimmed, `as_of` loads the version of the last kept event written by the given time, as `at_version` does.
1. **Mutual exclusivity**: You cannot specify both `at_version` and `as_of` in the same call. They represent different dimensions of history and combining them would be ambiguous.

Design temporal query endpoints for three categories of consumers:

- **Compliance audits**: "Show me this customer's KYC status as of the date we approved the transaction."
- **Customer support**: "What was this order's state when the customer called to complain?"
- **Incident investigation**: "Reconstruct this account at version 47 to determine what changed between versions 46 and 48."

______________________________________________________________________

## Applying the Pattern

### The event-sourced aggregate

A financial compliance domain with an `Account` aggregate that tracks identity verification and transaction limits:

```
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, ApplicationService, Domain, Event, apply
from protean.fields import Auto, DateTime, Float, Identifier, String

compliance = Domain(name="Compliance")


class VerificationStatus(Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    SUSPENDED = "suspended"


class AccountOpened(Event, part_of="Account"):
    account_id = Identifier()
    holder_name = String()
    email = String()


class IdentityVerified(Event, part_of="Account"):
    account_id = Identifier()
    verification_level = String()
    verified_at = DateTime()
    verified_by = String()


class TransactionLimitChanged(Event, part_of="Account"):
    account_id = Identifier()
    previous_limit = Float()
    new_limit = Float()
    reason = String()


class AccountSuspended(Event, part_of="Account"):
    account_id = Identifier()
    reason = String()
    suspended_at = DateTime()


class Account(Aggregate, event_sourced=True):
    account_id = Auto(identifier=True)
    holder_name = String()
    email = String()
    verification_status = String(
        choices=VerificationStatus,
        default=VerificationStatus.UNVERIFIED.value,
    )
    verification_level = String()
    verified_at = DateTime()
    verified_by = String()
    daily_transaction_limit = Float(default=1000.00)
    status = String(default="active")
    suspended_at = DateTime()
    suspension_reason = String()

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
        self.verification_status = VerificationStatus.UNVERIFIED.value
        self.daily_transaction_limit = 1000.00
        self.status = "active"

    @apply
    def on_identity_verified(self, event: IdentityVerified) -> None:
        self.verification_status = VerificationStatus.VERIFIED.value
        self.verification_level = event.verification_level
        self.verified_at = event.verified_at
        self.verified_by = event.verified_by

    @apply
    def on_transaction_limit_changed(self, event: TransactionLimitChanged) -> None:
        self.daily_transaction_limit = event.new_limit

    @apply
    def on_suspended(self, event: AccountSuspended) -> None:
        self.status = "suspended"
        self.verification_status = VerificationStatus.SUSPENDED.value
        self.suspended_at = event.suspended_at
        self.suspension_reason = event.reason
```

### Basic temporal query with `at_version`

Reconstruct the account after a specific number of events. Version 0 is the state after the first event. Version 1 adds the second event, etc.

The examples on this page read an account with five events. The `record_account_history` function below writes the five events in three saves:

```
from protean.utils.globals import current_domain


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
```

Read the account back at its current version and at version 1:

```
def inspect_account_at_version_1() -> None:
    # Account history: v0=Opened, v1=Verified, v2=LimitRaised(50k),
    #                  v3=LimitRaised(100k), v4=Suspended
    repo = current_domain.repository_for(Account)

    # Current state
    account_now = repo.get("acct-1001")
    assert account_now.status == "suspended"
    assert account_now._version == 4

    # State at version 1: just verified, limit still at default
    account_v1 = repo.get("acct-1001", at_version=1)
    assert account_v1.verification_status == "verified"
    assert account_v1.daily_transaction_limit == 1000.00
    assert account_v1.status == "active"
    assert account_v1._version == 1
```

### Point-in-time query with `as_of`

Reconstruct the account as it existed at a specific timestamp. Only events written on or before that moment are applied.

```
def account_at_quarter_end(quarter_end: datetime) -> Account:
    # For example: datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC)
    repo = current_domain.repository_for(Account)
    account_at_quarter = repo.get("acct-1001", as_of=quarter_end)

    print(f"Verification: {account_at_quarter.verification_status}")
    print(f"Limit: {account_at_quarter.daily_transaction_limit}")
    print(f"Version at that time: {account_at_quarter._version}")
    return account_at_quarter
```

`as_of` and timezone handling

Protean normalizes timezone-naive and timezone-aware timestamps before comparison. Pass your `as_of` timestamp in UTC for consistent results.

### Application service exposing temporal queries

Wrap temporal queries in an application service that provides a clean API for compliance and support teams:

```
from protean import use_case
from protean.utils.reflection import attributes


class AccountAuditService(ApplicationService, part_of=Account):
    @use_case
    def get_account_at_version(self, account_id: str, version: int) -> Account:
        """Reconstruct an account at a specific event version."""
        repo = current_domain.repository_for(Account)
        return repo.get(account_id, at_version=version)

    @use_case
    def get_account_as_of(self, account_id: str, timestamp: datetime) -> Account:
        """Reconstruct an account as of a specific date and time."""
        repo = current_domain.repository_for(Account)
        return repo.get(account_id, as_of=timestamp)

    @use_case
    def compare_account_versions(
        self, account_id: str, version_a: int, version_b: int
    ) -> dict:
        """Compare an account's state at two different versions."""
        repo = current_domain.repository_for(Account)
        account_a = repo.get(account_id, at_version=version_a)
        account_b = repo.get(account_id, at_version=version_b)

        changes = {}
        for field_name in attributes(account_a):
            val_a = getattr(account_a, field_name, None)
            val_b = getattr(account_b, field_name, None)
            if val_a != val_b:
                changes[field_name] = {"version_a": val_a, "version_b": val_b}

        return {
            "account_id": account_id,
            "version_a": version_a,
            "version_b": version_b,
            "changes": changes,
        }
```

### API endpoint for audit trail

Expose temporal queries through a REST API so compliance and support teams can run them without help from engineers:

```
from fastapi import FastAPI, HTTPException, Query

from protean.exceptions import ObjectNotFoundError
from protean.integrations.fastapi import DomainContextMiddleware

app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": compliance})


@app.get("/accounts/{account_id}/at-version/{version}")
async def get_account_at_version(account_id: str, version: int):
    try:
        account = AccountAuditService().get_account_at_version(account_id, version)
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "account_id": account.account_id,
        "verification_status": account.verification_status,
        "daily_transaction_limit": account.daily_transaction_limit,
        "version": account._version,
        "is_temporal": account._is_temporal,
    }


@app.get("/accounts/{account_id}/as-of")
async def get_account_as_of(
    account_id: str,
    timestamp: str = Query(..., description="ISO-8601 timestamp"),
):
    try:
        as_of = datetime.fromisoformat(timestamp)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        account = AccountAuditService().get_account_as_of(account_id, as_of)
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "account_id": account.account_id,
        "verification_status": account.verification_status,
        "daily_transaction_limit": account.daily_transaction_limit,
        "version": account._version,
        "is_temporal": account._is_temporal,
    }
```

### Read-only safety

Protean sets `_is_temporal=True` on every aggregate returned by a temporal query. The `raise_()` method checks this flag before accepting new events:

```
from protean.exceptions import IncorrectUsageError


def try_to_change_a_past_version() -> None:
    repo = current_domain.repository_for(Account)
    account_v1 = repo.get("acct-1001", at_version=1)
    assert account_v1._is_temporal is True

    try:
        account_v1.change_transaction_limit(999_999.00, "Attempted fraud")
    except IncorrectUsageError as exc:
        print(exc)
        # "Cannot raise events on a temporally-loaded aggregate.
        #  Temporal aggregates are read-only."
```

You can safely pass temporal aggregates to serializers, API layers, and reporting tools without defensive wrappers.

Field assignments raise too

A temporal aggregate is event-sourced, so assigning one of its fields raises `IncorrectUsageError`, as it does outside an `@apply` method on any event-sourced aggregate. With `raise_()` refusing new events, code cannot assign or delete a temporal aggregate's fields, or change a `List` or `Dict` field in place.

### Identity map bypass

Within a Unit of Work, once `get()` loads an aggregate or `repo.add()` saves it, later `get()` calls return that same instance from the identity map. Temporal queries **bypass** this cache:

```
from protean.core.unit_of_work import UnitOfWork


def load_current_and_past_in_one_unit_of_work() -> None:
    with UnitOfWork():
        repo = current_domain.repository_for(Account)

        account_current = repo.get("acct-1001")
        assert account_current._version == 4

        account_current.change_transaction_limit(5_000.00, reason="Temporary cap")
        repo.add(account_current)  # Tracked in the identity map until commit

        # Temporal query returns a separate, historical object
        account_v1 = repo.get("acct-1001", at_version=1)
        assert account_v1._version == 1
        assert account_v1 is not account_current

        # The identity map still holds the current version
        account_again = repo.get("acct-1001")
        assert account_again is account_current  # Same object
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
# Correct: model the reversal as a new event
def restore_transaction_limit(account_id: str, version: int) -> None:
    repo = current_domain.repository_for(Account)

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
