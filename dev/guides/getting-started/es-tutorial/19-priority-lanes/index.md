# Chapter 19: The Great Migration, Run on Priority Lanes

Fidelis acquires another bank and must migrate 2 million historical accounts. Running the migration through the normal pipeline would starve real-time production traffic: the events from existing customers' deposits and withdrawals would queue behind millions of migration events.

**Priority lanes** solve this by separating production traffic from bulk operations.

## The Problem

Without priority lanes, the migration floods the event stream:

```
Redis Stream (fidelis::account):
  [migration] [migration] [migration] [deposit] [migration] [migration] ...
```

A customer's deposit waits behind thousands of migration events. Response times spike. The support team gets angry calls.

## Configuring Priority Lanes

Add to `domain.toml`:

```
[server.priority_lanes]
enabled = true
threshold = 0          # Events with priority < 0 go to backfill
backfill_suffix = "backfill"
```

With this configuration, Protean creates **two streams** per category:

- **Primary**: `fidelis::account`, production traffic
- **Backfill**: `fidelis::account:backfill`, bulk/migration traffic

The `StreamSubscription` always drains the primary stream first. Backfill events are processed only when the primary is empty.

Priority lanes route events that a stream subscription reads. The outbox records each event's priority and publishes the event to the matching stream. Commands do not go through the outbox, so they have no lane. The chapter's code processes commands synchronously and leaves events asynchronous, with these lines before `domain.init()`:

```
# fragment
# Commands run inline, so domain.process() returns after the handler.
# Events go through the outbox to the server, which reads them by lane.
domain.config["command_processing"] = "sync"
```

The outbox lives in the default database. The in-memory database loses the outbox when `python fidelis.py` exits. The server then rebuilds the missing rows from the event store with the default priority, and every event lands on the primary stream. Give the outbox a database the server can read. Add this table to `domain.toml`:

```
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///fidelis.db"
```

Install the SQLite adapter and create the tables:

```
$ pip install "protean[sqlite]"
$ protean db setup --domain=fidelis
Database tables created successfully.
```

## The Priority Enum

```
# fragment
from protean.utils.processing import Priority, processing_priority

# Priority.BULK     = -100
# Priority.LOW      = -50
# Priority.NORMAL   =  0   (default)
# Priority.HIGH     =  50
# Priority.CRITICAL =  100
```

Events with priority **below the threshold** (default: 0) are routed to the backfill stream. Everything else goes to the primary stream.

## Running the Migration

Wrap bulk operations in the `processing_priority()` context manager:

```
# fragment
def migrate_legacy_accounts(legacy_accounts: list[dict]) -> None:
    with processing_priority(Priority.BULK):
        for i, legacy in enumerate(legacy_accounts):
            domain.process(
                OpenAccount(
                    account_number=legacy["number"],
                    holder_name=legacy["name"],
                    opening_deposit=legacy["balance"],
                )
            )
            if i % 10_000 == 0:
                print(f"Migrated {i:,} accounts...")

    print(f"Migration complete: {len(legacy_accounts):,} accounts queued.")
```

Every event raised by a command within the `processing_priority(Priority.BULK)` context carries the `BULK` priority, and the outbox publishes it to the backfill stream. The server reads production messages from the primary stream first.

## Nested Priorities

Contexts nest. The innermost wins:

```
# fragment
def migrate_around_a_vip_deposit(vip_account_id: str) -> None:
    with processing_priority(Priority.BULK):
        # These go to backfill stream
        domain.process(
            OpenAccount(
                account_number="MIGR-001",
                holder_name="Ada Lovelace",
                opening_deposit=100.0,
            )
        )

        # But a critical real-time deposit still goes to primary
        with processing_priority(Priority.CRITICAL):
            domain.process(MakeDeposit(account_id=vip_account_id, amount=1_000_000))

        # Back to BULK for remaining migration
        domain.process(
            OpenAccount(
                account_number="MIGR-002",
                holder_name="Alan Turing",
                opening_deposit=250.0,
            )
        )
```

## Per-Command Priority

You can also set priority on individual commands:

```
# fragment
def open_migrated_account() -> str:
    return domain.process(
        OpenAccount(
            account_number="MIGR-001", holder_name="Ada Lovelace", opening_deposit=100.0
        ),
        priority=Priority.BULK,
    )
```

## Monitoring the Migration

Save the Full Source below as `fidelis.py` and run it. It opens an account, makes one production deposit and three migration deposits:

```
$ python fidelis.py
[NORMAL] Account opened: 6ac53a94-8297-4338-bbd8-ccebff4239be
[NORMAL] Deposit of $1,000.00 made
[BULK] Deposit of $100.00 made
[BULK] Deposit of $200.00 made
[BULK] Deposit of $150.00 made

Final balance: $6450.00

All checks passed!
```

Start the server with `protean server --domain=fidelis`. The `NotificationHandler` prints each deposit it receives:

```
  [NOTIFY] Deposit of $1000.00 (paycheck)
  [NOTIFY] Deposit of $100.00 (migration-batch-001)
  [NOTIFY] Deposit of $200.00 (migration-batch-002)
  [NOTIFY] Deposit of $150.00 (migration-batch-003)
```

`protean subscriptions status` reports the primary streams:

```
$ protean subscriptions status --domain=fidelis
                                              Subscriptions: fidelis
┏━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━┓
┃ Handler               ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status ┃
┡━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━┩
│ NotificationHandler   │ stream │ fidelis::account         │   0 │       - │       0 │   - │         1 │ ok     │
│ AccountCommandHandler │ stream │ fidelis::account:command │   0 │       - │       0 │   - │         1 │ ok     │
│ OutboxProcessor       │ outbox │ default → default        │   0 │       - │       0 │   - │         - │ ok     │
└───────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴────────┘

3 subscription(s), 3 ok
```

Track the backfill stream with Redis. The `lag` field counts the migration events the handler has not yet received:

```
$ docker exec fidelis-redis redis-cli XINFO GROUPS fidelis::account:backfill
name
fidelis.NotificationHandler
consumers
1
pending
0
last-delivered-id
1797911281857-0
entries-read
3
lag
0
```

During a real migration the backfill lag falls over hours, as the server processes migration events whenever the primary stream is empty.

## How the Engine Processes

The `StreamSubscription` polling cycle:

1. **Read from primary stream** (non-blocking)
1. If messages found → process them, go to step 1
1. If primary is empty → **one blocking read on both streams** (1s max)
1. Process the primary messages from that read, then the backfill messages, and go to step 1

Production traffic always takes precedence. The backfill stream is only touched when production is idle.

## What We Built

- **Priority lanes** with primary and backfill streams.
- **`processing_priority(Priority.BULK)`** context manager for bulk operations.
- **Per-command priority** with `domain.process(..., priority=...)`.
- **Nested priority contexts** for mixed workloads.
- Production traffic isolation during large migrations.

That completes Part IV. The platform now has fact events, message tracing, DLQ management, monitoring, and priority lanes. In Part V, we learn to operate the complete system.

## Full Source

fidelis.py after chapter 19

```
"""Chapter 19: Priority Lanes

Demonstrates how to use priority lanes to separate production traffic from
bulk/migration operations.  When priority lanes are enabled in the server
configuration, events tagged with low priority are routed to a separate
"backfill" Redis Stream and processed only when the primary stream is empty.

The ``processing_priority`` context manager tags all commands processed within
its scope with the specified priority level.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    apply,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

from protean.utils.processing import Priority, processing_priority

# Priority.BULK     = -100
# Priority.LOW      = -50
# Priority.NORMAL   =  0   (default)
# Priority.HIGH     =  50
# Priority.CRITICAL =  100

domain = Domain(name="fidelis")


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class DepositMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class WithdrawalMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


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

    def deposit(self, amount: float, reference: str | None = None) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        self.raise_(
            DepositMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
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


class OpenAccount(Command, part_of=Account):
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class MakeDeposit(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


class MakeWithdrawal(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()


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
        account.deposit(command.amount, reference=command.reference)
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(command.amount, reference=command.reference)
        repo.add(account)


class NotificationHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        print(f"  [NOTIFY] Deposit of ${event.amount:.2f} ({event.reference})")


# Commands run inline, so domain.process() returns after the handler.
# Events go through the outbox to the server, which reads them by lane.
domain.config["command_processing"] = "sync"
domain.config["logging"]["level"] = "WARNING"
domain.init()


def migrate_legacy_accounts(legacy_accounts: list[dict]) -> None:
    with processing_priority(Priority.BULK):
        for i, legacy in enumerate(legacy_accounts):
            domain.process(
                OpenAccount(
                    account_number=legacy["number"],
                    holder_name=legacy["name"],
                    opening_deposit=legacy["balance"],
                )
            )
            if i % 10_000 == 0:
                print(f"Migrated {i:,} accounts...")

    print(f"Migration complete: {len(legacy_accounts):,} accounts queued.")


def migrate_around_a_vip_deposit(vip_account_id: str) -> None:
    with processing_priority(Priority.BULK):
        # These go to backfill stream
        domain.process(
            OpenAccount(
                account_number="MIGR-001",
                holder_name="Ada Lovelace",
                opening_deposit=100.0,
            )
        )

        # But a critical real-time deposit still goes to primary
        with processing_priority(Priority.CRITICAL):
            domain.process(MakeDeposit(account_id=vip_account_id, amount=1_000_000))

        # Back to BULK for remaining migration
        domain.process(
            OpenAccount(
                account_number="MIGR-002",
                holder_name="Alan Turing",
                opening_deposit=250.0,
            )
        )


def open_migrated_account() -> str:
    return domain.process(
        OpenAccount(
            account_number="MIGR-001", holder_name="Ada Lovelace", opening_deposit=100.0
        ),
        priority=Priority.BULK,
    )


if __name__ == "__main__":
    with domain.domain_context():
        # Normal production traffic — uses default NORMAL priority
        account_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=5000.00,
            )
        )
        print(f"[NORMAL] Account opened: {account_id}")

        domain.process(
            MakeDeposit(
                account_id=account_id,
                amount=1000.00,
                reference="paycheck",
            )
        )
        print("[NORMAL] Deposit of $1,000.00 made")

        # Bulk migration — uses BULK priority so events are routed to the
        # backfill lane and processed only when the primary lane is empty
        migration_deposits = [
            {"amount": 100.00, "reference": "migration-batch-001"},
            {"amount": 200.00, "reference": "migration-batch-002"},
            {"amount": 150.00, "reference": "migration-batch-003"},
        ]

        with processing_priority(Priority.BULK):
            for item in migration_deposits:
                domain.process(
                    MakeDeposit(
                        account_id=account_id,
                        amount=item["amount"],
                        reference=item["reference"],
                    )
                )
                print(f"[BULK] Deposit of ${item['amount']:.2f} made")

        # Verify final balance
        repo = current_domain.repository_for(Account)
        account = repo.get(account_id)
        print(f"\nFinal balance: ${account.balance:.2f}")

        # 5000 + 1000 + 100 + 200 + 150 = 6450
        assert account.balance == 6450.00
        print("\nAll checks passed!")
```

## Next

[Chapter 20: Rebuilding the World →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/20-rebuilding-projections/index.md)
