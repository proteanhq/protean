# Chapter 13: Looking Back in Time

A regulatory inquiry arrives: "What was account ACC-7742's balance on March 15th at 4:00 PM?" This is not about the current balance. It is about the balance at a specific moment in the past.

Event Sourcing makes this possible. Because we have the complete event history, we can reconstruct the aggregate at **any historical point**.

## Querying by Version

Use `at_version` to reconstruct the aggregate after a specific event:

```
# fragment
def account_at_version(account_id: str, version: int) -> Account:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    # What was the state after the given event?
    account = repo.get(account_id, at_version=version)
    print(f"Balance at version {version}: ${account.balance:.2f}")
    return account
```

The repository of an event-sourced aggregate is an `EventSourcedRepository`, and its `get()` takes `at_version` and `as_of`. `repository_for()` is annotated to return a `Repository`, so the `cast` tells the type checker which class it is.

Versions are 0-indexed. `at_version=0` gives you the state after the first event (the creation event). `at_version=5` gives you the state after the sixth event.

## Querying by Timestamp

Use `as_of` to reconstruct the aggregate at a specific point in time:

```
# fragment
def account_as_of(account_id: str, moment: datetime) -> Account:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    account = repo.get(account_id, as_of=moment)
    print(f"Balance on {moment:%B %d}: ${account.balance:.2f}")
    return account
```

Protean filters events by their timestamp, including only events written on or before the requested time.

Note

`at_version` and `as_of` are **mutually exclusive**. You cannot use both in the same query.

## Temporal Aggregates Are Read-Only

Historical state must not be modified. Protean enforces this:

```
# fragment
def try_to_change(account: Account) -> str:
    try:
        account.raise_(
            DepositMade(
                account_id=str(account.account_id), amount=100.00, reference="late"
            )
        )
    except IncorrectUsageError as e:
        # "Cannot raise events on a temporally-loaded aggregate..."
        print(e.args[0])
        return e.args[0]
    return ""
```

When an aggregate is loaded with `at_version` or `as_of`, it is marked as **temporal**. Any attempt to call `raise_()` raises `IncorrectUsageError`. This is a safety mechanism. You should never raise new events on a historical view.

## Interaction with Snapshots

Temporal queries work with snapshots:

- **`at_version`**: If a snapshot exists before the target version, Protean loads the snapshot and replays only the events between the snapshot and the target.
- **`as_of`**: Snapshots are not used (they may contain events after the target timestamp). Events are replayed from the beginning. A stream that [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) has trimmed is the exception. There, `as_of` loads the version of the last kept event written by the target time, as `at_version` does.

## Exploring Event History with the CLI

Save the Full Source below as `fidelis.py` and run it. It opens an account, makes four transactions and queries the account's past:

```
$ python fidelis.py
Account opened: 8f89ac8a-6282-4e51-b95c-b78cfb27234f

Current balance: $1500.00 (version 4)
Balance at version 2: $1700.00
Balance on December 22: $1700.00
Cannot raise events on a temporally-loaded aggregate. Temporal aggregates are read-only.

All checks passed!
```

The `protean events history` command shows the timeline of that account. Use the account ID your run printed:

```
$ protean events history --aggregate=Account --id=8f89ac8a-6282-4e51-b95c-b78cfb27234f --domain=fidelis
                           Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f)
┏━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Version ┃ Type                      ┃ Time                ┃ Data Keys                            ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│       0 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:44:05 │ account_id, holder_name,             │
│         │                           │                     │ account_number, opening_deposit      │
│       1 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
│       2 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
│       3 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
│       4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │ amount, reference, account_id        │
└─────────┴───────────────────────────┴─────────────────────┴──────────────────────────────────────┘

Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f): 5 event(s), current version: 4
```

Add `--data` to print each event's payload after the table:

```
$ protean events history --aggregate=Account --id=8f89ac8a-6282-4e51-b95c-b78cfb27234f --data --domain=fidelis
       Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f)
┏━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Version ┃ Type                      ┃ Time                ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│       0 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:44:05 │
│       1 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │
│       2 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │
│       3 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:44:05 │
│       4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:44:05 │
└─────────┴───────────────────────────┴─────────────────────┘

Event 0 (Fidelis.AccountOpened.v1):
{
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f",
  "holder_name": "Alice Johnson",
  "account_number": "ACC-001",
  "opening_deposit": 1000.0
}

Event 1 (Fidelis.DepositMade.v1):
{
  "amount": 500.0,
  "reference": "paycheck",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Event 2 (Fidelis.DepositMade.v1):
{
  "amount": 200.0,
  "reference": "refund",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Event 3 (Fidelis.WithdrawalMade.v1):
{
  "amount": 500.0,
  "reference": "rent",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Event 4 (Fidelis.DepositMade.v1):
{
  "amount": 300.0,
  "reference": "freelance",
  "account_id": "8f89ac8a-6282-4e51-b95c-b78cfb27234f"
}

Account (8f89ac8a-6282-4e51-b95c-b78cfb27234f): 5 event(s), current version: 4
```

This history helps with debugging. You can see exactly what happened to an aggregate and when.

## What We Built

- **`repo.get(id, at_version=N)`**: Reconstruct at a specific version.
- **`repo.get(id, as_of=datetime)`**: Reconstruct at a specific timestamp.
- **Read-only temporal aggregates** that prevent accidental mutations.
- **Event history CLI** for exploring an aggregate's timeline.

Temporal queries are a capability unique to Event Sourcing. Traditional CRUD systems cannot answer "what was the state at time T?" without complex auditing infrastructure. With Event Sourcing, it is a one-line query.

## Full Source

fidelis.py after chapter 13

```
"""Chapter 13: Temporal Queries

Demonstrates how to load an event-sourced aggregate at a specific point
in time or at a specific version.  Temporal aggregates are read-only —
they represent a historical snapshot and cannot raise new events.
"""

from datetime import UTC, datetime
from typing import cast

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventSourcedRepository,
    apply,
    handle,
    invariant,
)
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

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


class AccountClosed(Event, part_of="Account"):
    account_id: AccountId
    reason: str | None = None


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

    def close(self, reason: str | None = None) -> None:
        self.raise_(
            AccountClosed(
                account_id=str(self.account_id),
                reason=reason,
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

    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"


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


domain.config["logging"]["level"] = "WARNING"
domain.init()


def account_at_version(account_id: str, version: int) -> Account:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    # What was the state after the given event?
    account = repo.get(account_id, at_version=version)
    print(f"Balance at version {version}: ${account.balance:.2f}")
    return account


def account_as_of(account_id: str, moment: datetime) -> Account:
    repo = cast(EventSourcedRepository, current_domain.repository_for(Account))

    account = repo.get(account_id, as_of=moment)
    print(f"Balance on {moment:%B %d}: ${account.balance:.2f}")
    return account


def try_to_change(account: Account) -> str:
    try:
        account.raise_(
            DepositMade(
                account_id=str(account.account_id), amount=100.00, reference="late"
            )
        )
    except IncorrectUsageError as e:
        # "Cannot raise events on a temporally-loaded aggregate..."
        print(e.args[0])
        return e.args[0]
    return ""


if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        # Build up a transaction history
        # Event 0: AccountOpened  -> balance $1000
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        assert account_id is not None
        print(f"Account opened: {account_id}")

        # Event 1: DepositMade   -> balance $1500
        domain.process(
            MakeDeposit(account_id=account_id, amount=500.00, reference="paycheck")
        )

        # Event 2: DepositMade   -> balance $1700
        domain.process(
            MakeDeposit(account_id=account_id, amount=200.00, reference="refund")
        )

        # Capture a timestamp between events for as_of queries
        midpoint = datetime.now(UTC)

        # Event 3: WithdrawalMade -> balance $1200
        domain.process(
            MakeWithdrawal(account_id=account_id, amount=500.00, reference="rent")
        )

        # Event 4: DepositMade    -> balance $1500
        domain.process(
            MakeDeposit(account_id=account_id, amount=300.00, reference="freelance")
        )

        repo = current_domain.repository_for(Account)

        # --- Current state ---
        current = repo.get(account_id)
        print(f"\nCurrent balance: ${current.balance:.2f} (version {current._version})")
        assert current.balance == 1500.00

        # --- Temporal query: at_version ---
        # at_version=2 replays events 0, 1, and 2 (the first 3 events)
        historical = account_at_version(account_id, 2)
        assert historical.balance == 1700.00  # 1000 + 500 + 200

        # --- Temporal query: as_of ---
        # Load the aggregate as it was at the midpoint timestamp
        snapshot_in_time = account_as_of(account_id, midpoint)
        assert snapshot_in_time.balance == 1700.00  # Before rent withdrawal

        # --- Temporal aggregates are read-only ---
        message = try_to_change(historical)
        assert message.startswith("Cannot raise events")

        print("\nAll checks passed!")
```

## Next

[Chapter 14: Connecting to the Outside World →](https://docs.proteanhq.com/dev/tutorials/fidelis/14-connecting-outside-world/index.md)
