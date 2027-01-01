# Chapter 17: The Event Store as a Database

We have been working with events through aggregates, projections, and handlers for the entire tutorial. But we have never looked at the event store directly. Now we explore it as a database, reading raw events, viewing statistics, searching by type, and understanding the stream naming conventions.

## Starting with an Empty Event Store

This chapter's output counts only the events its own script writes, so empty the event store first. Remove the `fidelis-message-db` container, which deletes the events of the earlier chapters, and start a new one:

```
docker rm -f fidelis-message-db
docker run -d --name fidelis-message-db -p 5433:5432 ethangarofolo/message-db:1.3.1
```

## Reading Events from a Stream

Save the Full Source below as `fidelis.py` and run it. It opens two accounts, each with a deposit and a withdrawal:

```
$ python fidelis.py
Account ACC-001 opened: a39bd011-6447-4650-b061-6da8e4163c96
Account ACC-002 opened: fae6acb0-c3e8-4d1d-af2e-34cb07b340f1
```

The new Message DB container takes a few seconds to start. If the script cannot connect to it, wait a few seconds and run the script again.

View the events of the first account. Use the account ID your run printed:

```
$ protean events read "fidelis::account-a39bd011-6447-4650-b061-6da8e4163c96" --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃ Data Keys                                  ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │ account_id, holder_name, account_number,   │
│          │            │                           │                     │ opening_deposit                            │
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
└──────────┴────────────┴───────────────────────────┴─────────────────────┴────────────────────────────────────────────┘

Showing 3 event(s) from position 0
```

Add `--data` to see full payloads:

```
$ protean events read "fidelis::account-a39bd011-6447-4650-b061-6da8e4163c96" --data --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │
└──────────┴────────────┴───────────────────────────┴─────────────────────┘

Event 0 (Fidelis.AccountOpened.v1):
{
  "account_id": "a39bd011-6447-4650-b061-6da8e4163c96",
  "holder_name": "Alice Johnson",
  "account_number": "ACC-001",
  "opening_deposit": 1000.0
}

Event 1 (Fidelis.DepositMade.v1):
{
  "amount": 500.0,
  "reference": "paycheck",
  "account_id": "a39bd011-6447-4650-b061-6da8e4163c96"
}

Event 2 (Fidelis.WithdrawalMade.v1):
{
  "amount": 200.0,
  "reference": "rent",
  "account_id": "a39bd011-6447-4650-b061-6da8e4163c96"
}

Showing 3 event(s) from position 0
```

Use `--from` and `--limit` for pagination:

```
$ protean events read "fidelis::account-a39bd011-6447-4650-b061-6da8e4163c96" --from=1 --limit=2 --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃ Data Keys                     ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id │
└──────────┴────────────┴───────────────────────────┴─────────────────────┴───────────────────────────────┘

Showing 2 event(s) from position 1
```

## Reading Category Streams

Omit the instance ID to read across all accounts:

```
$ protean events read "fidelis::account" --limit=10 --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                      ┃ Time                ┃ Data Keys                                  ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          2 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │ account_id, holder_name, account_number,   │
│          │            │                           │                     │ opening_deposit                            │
│        1 │          4 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        2 │          6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        0 │          8 │ Fidelis.AccountOpened.v1  │ 2026-12-22 03:39:37 │ account_id, holder_name, account_number,   │
│          │            │                           │                     │ opening_deposit                            │
│        1 │         10 │ Fidelis.DepositMade.v1    │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
│        2 │         12 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │ amount, reference, account_id              │
└──────────┴────────────┴───────────────────────────┴─────────────────────┴────────────────────────────────────────────┘

Showing 6 event(s) from position 0
```

This returns events from all account instances, ordered by `global_position`.

## Stream Naming Conventions

| Stream            | Pattern                              | Example                             |
| ----------------- | ------------------------------------ | ----------------------------------- |
| Instance stream   | `{domain}::{category}-{id}`          | `fidelis::account-acc-001`          |
| Category stream   | `{domain}::{category}`               | `fidelis::account`                  |
| Command stream    | `{domain}::{category}:command-{id}`  | `fidelis::account:command-acc-001`  |
| Snapshot stream   | `{domain}::{category}:snapshot-{id}` | `fidelis::account:snapshot-acc-001` |
| Fact event stream | `{domain}::{category}-fact-{id}`     | `fidelis::account-fact-acc-001`     |

The stream category is derived from the aggregate's class name (lowercased, underscored).

## Domain-Wide Statistics

```
$ protean events stats --domain=fidelis
┏━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Aggregate     ┃ Stream Category         ┃ ES? ┃ Instances ┃ Events ┃ Latest Type               ┃ Latest Time         ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│ Account       │ fidelis::account        │ Yes │         2 │      6 │ Fidelis.WithdrawalMade.v1 │ 2026-12-22 03:39:37 │
│ DefaultOutbox │ fidelis::default_outbox │ No  │         0 │      0 │ -                         │ -                   │
│ MemoryOutbox  │ fidelis::memory_outbox  │ No  │         0 │      0 │ -                         │ -                   │
└───────────────┴─────────────────────────┴─────┴───────────┴────────┴───────────────────────────┴─────────────────────┘

Total: 6 event(s) across 2 aggregate instance(s)
```

This gives you a high-level view of the event store: the aggregates, their event counts, and the latest activity. The `DefaultOutbox` and `MemoryOutbox` rows are the outbox aggregates Protean registers for itself. They hold no events.

## Searching by Event Type

Find all events of a specific type:

```
$ protean events search --type=DepositMade --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                  ┃ Stream                 ┃ Time                ┃ Data Keys             ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│        1 │          4 │ Fidelis.DepositMade.… │ fidelis::account-a39b… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        1 │         10 │ Fidelis.DepositMade.… │ fidelis::account-fae6… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
└──────────┴────────────┴───────────────────────┴────────────────────────┴─────────────────────┴───────────────────────┘

Found 2 event(s) matching type 'DepositMade'
```

Searches support partial matching and are case-insensitive. A search for `deposit` also finds the `MakeDeposit` commands in the command streams:

```
$ protean events search --type=deposit --domain=fidelis
┏━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Position ┃ Global Pos ┃ Type                  ┃ Stream                 ┃ Time                ┃ Data Keys             ┃
┡━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│        0 │          3 │ Fidelis.MakeDeposit.… │ fidelis::account:comm… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        1 │          4 │ Fidelis.DepositMade.… │ fidelis::account-a39b… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        0 │          9 │ Fidelis.MakeDeposit.… │ fidelis::account:comm… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
│        1 │         10 │ Fidelis.DepositMade.… │ fidelis::account-fae6… │ 2026-12-22 03:39:37 │ amount, reference,    │
│          │            │                       │                        │                     │ account_id            │
└──────────┴────────────┴───────────────────────┴────────────────────────┴─────────────────────┴───────────────────────┘

Found 4 event(s) matching type 'deposit'
```

## Event Store Positions

Two position numbers appear in event listings:

- **Position**: The event's index within its specific stream (0-indexed). This is the aggregate's version number.
- **Global Position**: A monotonically increasing counter across the **entire** event store. This establishes a total ordering of all events, regardless of which aggregate they belong to.

Global position is critical for projection rebuilding (events must be replayed in global order) and for subscription position tracking.

## Memory vs. MessageDB

The memory event store keeps events inside one process and loses them when the process exits. It suits tests. Each `protean events` command reads the event store from a new process, so these commands need a persistent event store such as **MessageDB**, a PostgreSQL-based event store.

The MessageDB event store comes with the `message-db` extra:

```
pip install "protean[shell,redis,message-db]"
```

```
[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://message_store@localhost:5433/message_store}"
```

MessageDB provides:

- Persistent storage with PostgreSQL durability
- Optimistic concurrency control
- Efficient category reads and stream queries
- SQL access for ad-hoc analysis

The domain code does not change, only the configuration.

## What We Built

- **`protean events read`** for reading raw events from streams.
- **`protean events stats`** for domain-wide statistics.
- **`protean events search`** for finding events by type.
- Understanding of **stream naming conventions**.
- Understanding of **position** vs. **global position**.
- **Memory** vs. **MessageDB** event store adapters.

The event store is not just an implementation detail. It is a database of facts about your business. When you query the event store directly, you can debug problems and analyze your data.

## Full Source

fidelis.py after chapter 17

```
"""Chapter 17: Event Store as a Database

The script opens two accounts. Then inspect the event store with:

    protean events read "fidelis::account-<account-id>" --domain=fidelis
    protean events stats --domain=fidelis
    protean events search --type=DepositMade --domain=fidelis
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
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


domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        for number, holder in (("ACC-001", "Alice Johnson"), ("ACC-002", "Bob Smith")):
            account_id = domain.process(
                OpenAccount(
                    account_number=number,
                    holder_name=holder,
                    opening_deposit=1000.00,
                ),
                asynchronous=False,
            )
            assert account_id is not None
            domain.process(
                MakeDeposit(account_id=account_id, amount=500.00, reference="paycheck"),
                asynchronous=False,
            )
            domain.process(
                MakeWithdrawal(account_id=account_id, amount=200.00, reference="rent"),
                asynchronous=False,
            )
            print(f"Account {number} opened: {account_id}")
```

## Next

[Chapter 18: The Full Picture →](https://docs.proteanhq.com/dev/tutorials/fidelis/18-the-full-picture/index.md)
