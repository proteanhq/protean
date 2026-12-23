# Chapter 11: Upcasting Events When Requirements Change

Six months after launch, new anti-money-laundering regulations require that every deposit record its **source type**, whether the funds came from cash, wire transfer, ACH, or check. The `DepositMade` event needs a new `source_type` field.

But the event store contains hundreds of thousands of historical `DepositMade` events that lack this field. Rewriting history is not an option, that defeats the purpose of Event Sourcing.

The answer is **upcasting**: transparently transforming old event payloads into the current schema during deserialization. The old events are never rewritten. Protean upgrades the old events each time it reads them.

## Versioning the Event

First, bump the event to v2 and add the new field:

```
# fragment
class DepositMade(Event, part_of="Account"):
    """v2 adds a source_type field to track how the deposit originated."""

    __version__ = 2

    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    source_type: String(default="unknown")
```

The `__version__ = 2` attribute tells Protean this is the current schema. Historical events stored as `"v1"` will need transformation.

## Writing the Upcaster

```
# fragment
class UpcastDepositV1ToV2(
    Upcaster,
    event_type=DepositMade,
    from_version=1,
    to_version=2,
):
    """Transform v1 DepositMade events to v2 by adding source_type.

    Old v1 events stored in the event store lack the source_type field.
    This upcaster ensures they are transparently upgraded when replayed,
    defaulting source_type to "unknown" since the original source is lost.
    """

    def upcast(self, data: dict) -> dict:
        data["source_type"] = "unknown"
        return data
```

The upcaster is a simple class:

- **`event_type=DepositMade`**: Which event this upcaster handles.
- **`from_version=1`, `to_version=2`**: The version transition.
- **`upcast(self, data: dict) -> dict`**: Transforms the old payload. Here, we add `source_type = "unknown"` since we cannot determine the source for historical deposits.

## How It Works

When the event store reads a message with type `Fidelis.DepositMade.v1`:

1. Protean looks up the upcaster chain for `DepositMade`
1. Finds `v1 → v2` upcaster
1. Calls `upcast()` to transform the data
1. Instantiates the current `DepositMade` (v2) class with the transformed data

The historical event in the store is untouched. The transformation happens at read time, lazily.

## Chaining Upcasters

Later, regulations add a `currency` field. Bump to v3:

```
# fragment
class DepositMade(Event, part_of="Account"):
    __version__ = 3

    account_id: Identifier(required=True)
    amount: Float(required=True)
    source_type: String(default="unknown")
    currency: String(default="USD")  # NEW in v3
    reference: String()


class UpcastDepositV2ToV3(
    Upcaster,
    event_type=DepositMade,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data
```

Protean automatically chains: **v1 → v2 → v3**. A historical v1 event passes through both upcasters before reaching the handler.

## Startup Validation

During `domain.init()`, Protean validates upcaster chains:

- **No duplicate registrations**: Two upcasters for the same `from_version → to_version` transition
- **No cycles**: V1 → v2 → v1 would loop forever
- **Convergent chains**: All paths must reach the same terminal version (the current `__version__`)

If any validation fails, `domain.init()` raises an error immediately.

A chain that reaches the current version but leaves out an older one passes `domain.init()`. If `DepositMade` at version 3 had only a v1 → v3 upcaster, the domain would start and a stored v2 event would fail to load. `protean check` reports the uncovered version as an `UPCASTER_GAP` warning. See [Version gaps](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/#version-gaps-protean-check).

## Performance

- **Current events (v2 reading v2)**: Zero overhead. Direct type lookup, no upcasting.
- **Old events (v1 reading v2)**: O(N) where N is the number of version hops. For v1 → v3 with two upcasters, N = 2. Two upcaster calls per event add a negligible cost.
- **Never rewrite events**: The event store is append-only in normal operation, and upcasting respects that by transforming old payloads in memory. A deliberate operator migration is the separate exception; see [Migration Strategies](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#migration-strategies).

## What We Built

- **Event versioning** with `__version__ = 2` on the event class.
- An **upcaster** declared as a subclass of `Upcaster` that transforms old payloads.
- **Upcaster chains** that automatically compose (v1 → v2 → v3).
- **Startup validation** that catches broken chains at init time.
- **Lazy migration**: Events are never rewritten, only transformed at read time.

For a schema change like this one, upcasting takes the place of rewriting the stored events. The events stay as they were written, and the system keeps running. When an upcaster chain grows long enough that keeping it costs more than it saves, rewriting the stored events becomes the better choice. [ADR-0040](https://docs.proteanhq.com/dev/adr/0040-schema-evolution-ladder/index.md) describes each option and when it applies.

## Full Source

fidelis.py after chapter 11

```
"""Chapter 11: Event Upcasting

Demonstrates how to evolve event schemas over time using upcasters.
When a stored event's version no longer matches the current event class,
an upcaster transforms the old payload into the new shape during replay.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    Upcaster,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class DepositMade(Event, part_of="Account"):
    """v2 adds a source_type field to track how the deposit originated."""

    __version__ = 2

    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    source_type: String(default="unknown")


class WithdrawalMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class AccountClosed(Event, part_of="Account"):
    account_id: Identifier(required=True)
    reason: String()


class Account(Aggregate, event_sourced=True):
    account_number: String(max_length=20, required=True)
    holder_name: String(max_length=100, required=True)
    balance: Float(default=0.0)
    status: String(max_length=20, default="ACTIVE")

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance is not None and self.balance < 0:
            raise ValidationError(
                {"balance": ["Insufficient funds: balance cannot be negative"]}
            )

    @invariant.post
    def closed_account_must_have_zero_balance(self):
        if self.status == "CLOSED" and self.balance != 0:
            raise ValidationError(
                {"status": ["Cannot close account with non-zero balance"]}
            )

    @classmethod
    def open(cls, account_number: str, holder_name: str, opening_deposit: float):
        account = cls._create_new()
        account.raise_(
            AccountOpened(
                account_id=str(account.id),
                account_number=account_number,
                holder_name=holder_name,
                opening_deposit=opening_deposit,
            )
        )
        return account

    def deposit(
        self, amount: float, reference: str | None = None, source_type: str = "manual"
    ) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        self.raise_(
            DepositMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
                source_type=source_type,
            )
        )

    def withdraw(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        self.raise_(
            WithdrawalMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
            )
        )

    def close(self, reason: str | None = None) -> None:
        self.raise_(
            AccountClosed(
                account_id=str(self.id),
                reason=reason,
            )
        )

    @apply
    def on_account_opened(self, event: AccountOpened):
        self.id = event.account_id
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

    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"


class UpcastDepositV1ToV2(
    Upcaster,
    event_type=DepositMade,
    from_version=1,
    to_version=2,
):
    """Transform v1 DepositMade events to v2 by adding source_type.

    Old v1 events stored in the event store lack the source_type field.
    This upcaster ensures they are transparently upgraded when replayed,
    defaulting source_type to "unknown" since the original source is lost.
    """

    def upcast(self, data: dict) -> dict:
        data["source_type"] = "unknown"
        return data


class OpenAccount(Command, part_of=Account):
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class MakeDeposit(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    source_type: String(default="manual")


class MakeWithdrawal(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class CloseAccount(Command, part_of=Account):
    account_id: Identifier(required=True)
    reason: String()


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def handle_open_account(self, command: OpenAccount):
        account = Account.open(
            account_number=command.account_number,
            holder_name=command.holder_name,
            opening_deposit=command.opening_deposit,
        )
        current_domain.repository_for(Account).add(account)
        return str(account.id)

    @handle(MakeDeposit)
    def handle_make_deposit(self, command: MakeDeposit):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(
            command.amount,
            reference=command.reference,
            source_type=command.source_type,
        )
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount, reference=command.reference)
        repo.add(account)

    @handle(CloseAccount)
    def handle_close_account(self, command: CloseAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.close(reason=command.reason)
        repo.add(account)


domain.config["logging"]["level"] = "WARNING"
domain.init()
if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        # Open an account and make deposits with the new v2 schema
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        print(f"Account opened: {account_id}")

        # This deposit is written with v2 schema (includes source_type)
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=500.00,
                reference="paycheck",
                source_type="payroll",
            )
        )
        print("Deposit of $500.00 made (source_type=payroll)")

        # In a real system, older deposits already in the store would have
        # been written as v1 (without source_type). When those events are
        # replayed, the UpcastDepositV1ToV2 upcaster automatically adds
        # source_type="unknown" so the v2 DepositMade class can deserialize
        # them without error.

        # Make another deposit with a different source
        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=250.00,
                reference="wire-transfer",
                source_type="bank_transfer",
            )
        )
        print("Deposit of $250.00 made (source_type=bank_transfer)")

        # Reload the account — replays all events from the store
        repo = current_domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nAccount holder: {account.holder_name}")
        print(f"Balance: ${account.balance:.2f}")
        print(f"Version: {account._version}")

        # Verify the upcaster is registered
        assert UpcastDepositV1ToV2.meta_.event_type == DepositMade
        assert UpcastDepositV1ToV2.meta_.from_version == 1
        assert UpcastDepositV1ToV2.meta_.to_version == 2

        assert account.balance == 1750.00  # 1000 + 500 + 250
        print("\nAll checks passed!")
```

## Next

[Chapter 12: Snapshots for High-Volume Accounts →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/12-snapshots/index.md)
