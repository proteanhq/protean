# Chapter 16: Rebuilding the World

The finance team changes their regulatory reporting requirements. The `AccountSummary` projection needs new fields and different aggregation logic. Rather than writing a complex data migration, we **rebuild the projection from scratch**: truncate the existing data, replay all events through the updated projector, and the new projection materializes automatically.

## Starting with an Empty Event Store

This chapter's output counts only the events its own script writes, so empty the event store first. Remove the `fidelis-message-db` container, which deletes the events of the earlier chapters, and start a new one:

```
docker rm -f fidelis-message-db
docker run -d --name fidelis-message-db -p 5433:5432 ethangarofolo/message-db:1.3.1
```

## How Projection Rebuilding Works

1. **Discover** the projectors for the target projection
1. **Truncate** the existing projection data
1. **Read** all events from the relevant stream categories in `global_position` order
1. **Dispatch** each event through the projector handlers
1. **Report** the result: events processed, events skipped, errors

## Rebuilding Programmatically

```
# fragment
def rebuild_account_summaries() -> RebuildResult:
    with domain.domain_context():
        result = domain.rebuild_projection(AccountSummary)
        print(
            f"Rebuilt '{result.projection_name}': "
            f"{result.events_dispatched} events processed, "
            f"{result.events_skipped} skipped"
        )
    return result
```

The `RebuildResult` contains:

- `projection_name`: Which projection was rebuilt
- `events_dispatched`: Number of events processed
- `events_skipped`: Events whose type could not be resolved
- `errors`: Any exceptions during processing

## Rebuilding via CLI

Save the Full Source below as `fidelis.py` and run it. It opens an account with three transactions and rebuilds the projection in code:

```
$ python fidelis.py
Account b3db2c90-9b0f-46bf-a502-66b7e66e5035 created with 3 transactions
Before rebuild - Balance: $1300.00, Transactions: 3
Rebuilt 'AccountSummary': 3 events processed, 0 skipped

=== Rebuild Result ===
Projection: AccountSummary
Projectors processed: 1
Categories processed: 1
Events dispatched: 3
Events skipped: 0
Success: True

After rebuild - Balance: $1300.00, Transactions: 3

All checks passed!
```

The new Message DB container takes a few seconds to start. If the script cannot connect to it, wait a few seconds and run the script again.

Rebuild a specific projection from the CLI:

```
$ protean projection rebuild --projection=AccountSummary --domain=fidelis
Rebuilt projection 'AccountSummary': 3 events processed through 1 projector(s) across 1 category/categories.
```

Rebuild all projections:

```
$ protean projection rebuild --domain=fidelis
  AccountSummary: 3 events processed
Rebuilt 1 projection(s), 3 total events processed.
```

Use `--batch-size` to control memory usage for large replays:

```
$ protean projection rebuild --projection=AccountSummary --batch-size=1000 --domain=fidelis
Rebuilt projection 'AccountSummary': 3 events processed through 1 projector(s) across 1 category/categories.
```

## Upcasters Apply Automatically

Events stored as v1 are automatically upcasted during replay. The upcaster chain runs inside `to_domain_object()`, so the projector always receives the current event version. Your projectors only need to handle the latest schema.

## Skipped Events

The rebuild skips an event whose type it cannot resolve (a deprecated event with no upcaster chain) and logs a warning instead of failing. As a result, a single deprecated event type does not block the entire rebuild.

## When to Rebuild

| Scenario                                | Action                                    |
| --------------------------------------- | ----------------------------------------- |
| Projector logic changed                 | Rebuild affected projection               |
| New projection added to existing system | Rebuild to backfill data                  |
| Projection data corrupted               | Rebuild from events                       |
| Schema migration                        | Update projector + rebuild                |
| After deploying upcasters               | Rebuild if projectors use upcasted events |

Stop the server first

Stop `protean server` before rebuilding projections to avoid conflicts with concurrent event processing. After the rebuild, restart the server. It will resume from the current stream position.

## Idempotent Rebuilds

Rebuilds are idempotent. The process truncates the projection table first, then replays from scratch. Running it twice produces the same result. This makes rebuilds safe to retry if they fail midway.

## What We Built

- **`domain.rebuild_projection()`** for programmatic rebuilding.
- **`protean projection rebuild`** CLI for operational use.
- Automatic **upcaster integration** during replay.
- **Graceful handling** of deprecated event types.
- The confidence that projections can always be regenerated from the event store.

This is a fundamental advantage of Event Sourcing: the event store is the source of truth, and all read models can be rebuilt from it at any time.

## Full Source

fidelis.py after chapter 16

```
"""Chapter 16: Rebuilding Projections

Demonstrates how to rebuild a projection by replaying events from the event
store through its projectors.  The ``domain.rebuild_projection()`` method
truncates existing projection data and replays all historical events, applying
upcasters automatically during replay.

This is useful when:
- A projector's logic changes and the read model needs to be re-derived
- A new projection is added and needs to be backfilled from existing events
- Projection data becomes corrupted or out of sync
"""

import datetime

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    Projection,
    Projector,
    apply,
    handle,
    invariant,
)
from protean.core.projector import on
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain
from protean.utils.projection_rebuilder import RebuildResult

domain = Domain(name="fidelis")


type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId
    account_number: str
    holder_name: str
    opening_deposit: float


class DepositMade(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    reference: str | None = None


class WithdrawalMade(Event, part_of="Account"):
    account_id: AccountId
    amount: float
    reference: str | None = None


class Account(Aggregate, event_sourced=True):
    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    status: str = field(max_length=20, default="ACTIVE")

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance is not None and self.balance < 0:
            raise ValidationError(
                {"balance": ["Insufficient funds: balance cannot be negative"]}
            )

    @classmethod
    def open(cls, account_number: str, holder_name: str, opening_deposit: float):
        account = cls._create_new()
        account.raise_(
            AccountOpened(
                account_id=str(account.account_id),
                account_number=account_number,
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    def deposit(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        self.raise_(
            DepositMade(
                account_id=str(self.account_id),
                amount=amount,
                reference=reference,
            )
        )

    def withdraw(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        self.raise_(
            WithdrawalMade(
                account_id=str(self.account_id),
                amount=amount,
                reference=reference,
            )
        )

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.account_id = event.account_id
        self.account_number = event.account_number
        self.holder_name = event.holder_name
        self.balance = event.opening_deposit
        self.status = "ACTIVE"

    @apply
    def on_deposit_made(self, event: DepositMade):
        self.balance += event.amount

    @apply
    def on_withdrawal_made(self, event: WithdrawalMade):
        self.balance -= event.amount


class OpenAccount(Command, part_of=Account):
    account_number: str
    holder_name: str
    opening_deposit: float


class MakeDeposit(Command, part_of=Account):
    account_id: AccountId
    amount: float
    reference: str | None = None


class MakeWithdrawal(Command, part_of=Account):
    account_id: AccountId
    amount: float
    reference: str | None = None


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account.open(
            account_number=command.account_number,
            holder_name=command.holder_name,
            opening_deposit=command.opening_deposit,
        )
        current_domain.repository_for(Account).add(account)
        return str(account.account_id)

    @handle(MakeDeposit)
    def handle_make_deposit(self, command: MakeDeposit):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(command.amount, reference=command.reference)
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount, reference=command.reference)
        repo.add(account)


class AccountSummary(Projection):
    """A read-optimized view of account data for the dashboard."""

    account_id: AccountId = auto(identifier=True)
    account_number: str = field(max_length=20)
    holder_name: str = field(max_length=100)
    balance: float = 0.0
    transaction_count: int = 0
    last_transaction_at: datetime.datetime | None = None


class AccountSummaryProjector(
    Projector,
    projector_for=AccountSummary,
    aggregates=[Account],
):
    """Maintains the AccountSummary projection from Account events."""

    @on(AccountOpened)
    def on_account_opened(self, event: AccountOpened):
        summary = AccountSummary(
            account_id=event.account_id,
            account_number=event.account_number,
            holder_name=event.holder_name,
            balance=event.opening_deposit,
            transaction_count=1,
            last_transaction_at=event._metadata.headers.time,
        )
        current_domain.repository_for(AccountSummary).add(summary)

    @on(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        repo = current_domain.repository_for(AccountSummary)
        summary = repo.get(event.account_id)
        summary.balance += event.amount
        summary.transaction_count += 1
        summary.last_transaction_at = event._metadata.headers.time
        repo.add(summary)

    @on(WithdrawalMade)
    def on_withdrawal_made(self, event: WithdrawalMade):
        repo = current_domain.repository_for(AccountSummary)
        summary = repo.get(event.account_id)
        summary.balance -= event.amount
        summary.transaction_count += 1
        summary.last_transaction_at = event._metadata.headers.time
        repo.add(summary)


domain.config["logging"]["level"] = "WARNING"
domain.init()


def rebuild_account_summaries() -> RebuildResult:
    with domain.domain_context():
        result = domain.rebuild_projection(AccountSummary)
        print(
            f"Rebuilt '{result.projection_name}': "
            f"{result.events_dispatched} events processed, "
            f"{result.events_skipped} skipped"
        )
    return result


if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        # Build up some history
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        assert account_id is not None
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=500.00,
                reference="paycheck",
            )
        )
        domain.process(
            MakeWithdrawal(
                account_id=account_id,
                amount=200.00,
                reference="groceries",
            )
        )
        print(f"Account {account_id} created with 3 transactions")

        # Verify projection is up to date via the read-only view
        view = current_domain.view_for(AccountSummary)
        summary = view.get(account_id)
        print(
            f"Before rebuild - Balance: ${summary.balance:.2f}, "
            f"Transactions: {summary.transaction_count}"
        )

        # Rebuild the projection from scratch by replaying all events
        result = rebuild_account_summaries()

        print("\n=== Rebuild Result ===")
        print(f"Projection: {result.projection_name}")
        print(f"Projectors processed: {result.projectors_processed}")
        print(f"Categories processed: {result.categories_processed}")
        print(f"Events dispatched: {result.events_dispatched}")
        print(f"Events skipped: {result.events_skipped}")
        print(f"Success: {result.success}")

        # Verify the rebuilt projection matches the original
        rebuilt_summary = view.get(account_id)
        print(
            f"\nAfter rebuild - Balance: ${rebuilt_summary.balance:.2f}, "
            f"Transactions: {rebuilt_summary.transaction_count}"
        )

        assert rebuilt_summary.balance == 1300.00  # 1000 + 500 - 200
        assert rebuilt_summary.transaction_count == 3
        assert result.success
        print("\nAll checks passed!")
```

## Next

[Chapter 17: The Event Store as a Database →](https://docs.proteanhq.com/dev/tutorials/fidelis/17-event-store-database/index.md)
