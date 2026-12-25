# Chapter 22: The Full Picture

We have built a complete digital banking platform from the ground up. In this final chapter, we step back and survey the full architecture, add a multi-aggregate projection, present the complete production configuration, and review every tool at our disposal.

## A Multi-Aggregate Projection

So far, our projections consumed events from a single aggregate. But what about an **activity feed** that combines account transactions and transfers into one unified view?

```
# fragment
class ActivityFeed(Projection):
    """A cross-aggregate projection that tracks all account activity,
    including deposits, withdrawals, and completed transfers."""

    entry_id: Identifier(identifier=True, required=True, max_length=255)
    account_id: String(max_length=50, required=True)
    entry_type: String(max_length=30, required=True)
    amount: Float(default=0.0)
    description: String(max_length=255)
    timestamp: DateTime()
```

```
# fragment
class ActivityFeedProjector(
    Projector,
    projector_for=ActivityFeed,
    aggregates=[Account, Transfer],
):
    """Maintains the ActivityFeed by listening to events from both the
    Account and Transfer aggregates."""

    @on(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        entry = ActivityFeed(
            entry_id=event._metadata.headers.id,
            account_id=event.account_id,
            entry_type="deposit",
            amount=event.amount,
            description=f"Deposit: {event.reference or 'no reference'}",
            timestamp=event._metadata.headers.time,
        )
        current_domain.repository_for(ActivityFeed).add(entry)

    @on(WithdrawalMade)
    def on_withdrawal_made(self, event: WithdrawalMade):
        entry = ActivityFeed(
            entry_id=event._metadata.headers.id,
            account_id=event.account_id,
            entry_type="withdrawal",
            amount=event.amount,
            description=f"Withdrawal: {event.reference or 'no reference'}",
            timestamp=event._metadata.headers.time,
        )
        current_domain.repository_for(ActivityFeed).add(entry)

    @on(TransferCompleted)
    def on_transfer_completed(self, event: TransferCompleted):
        entry = ActivityFeed(
            entry_id=event._metadata.headers.id,
            account_id=event.transfer_id,
            entry_type="transfer_completed",
            amount=0.0,
            description=f"Transfer {event.transfer_id} completed",
            timestamp=event._metadata.headers.time,
        )
        current_domain.repository_for(ActivityFeed).add(entry)
```

The key difference is **`aggregates=[Account, Transfer]`**: this projector subscribes to events from both aggregates and combines them into a single projection.

## The Complete Production Configuration

The production configuration uses the PostgreSQL, Redis and MessageDB adapters, and the Observatory needs the `server` extra. Install the extras:

```
pip install "protean[shell,postgresql,redis,message-db,server]"
```

```
# domain.toml (production)
event_processing = "async"
command_processing = "async"
snapshot_threshold = 100

[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"

[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"

[server]
default_subscription_type = "stream"
# Fills only fields the server defaults leave unset, such as circuit_breaker_threshold
default_subscription_profile = "production"
messages_per_tick = 100

[server.stream_subscription]
blocking_timeout_ms = 100
max_retries = 5
retry_delay_seconds = 2
enable_dlq = true

[server.priority_lanes]
enabled = true
threshold = 0
backfill_suffix = "backfill"
```

This configuration uses:

- **PostgreSQL** for projections and read models
- **Redis** for message brokering (streams, consumer groups)
- **MessageDB** (PostgreSQL-backed) for the event store
- **StreamSubscription** for all handlers
- **Priority lanes** for bulk migration isolation
- **DLQ** for failed message management

## CLI Reference

| Command                                            | Purpose                               |
| -------------------------------------------------- | ------------------------------------- |
| `protean server --domain=fidelis`                  | Start the async processing engine     |
| `protean observatory --domain=fidelis`             | Launch the observability dashboard    |
| `protean shell --domain=fidelis`                   | Interactive shell with domain context |
| `protean snapshot create --domain=fidelis`         | Create aggregate snapshots            |
| `protean projection rebuild --domain=fidelis`      | Rebuild projections from events       |
| `protean events read <stream>`                     | Read events from a stream             |
| `protean events stats`                             | View domain-wide event statistics     |
| `protean events search --type=<type>`              | Search for events by type             |
| `protean events history --aggregate=<A> --id=<id>` | View aggregate timeline               |
| `protean events trace <correlation_id>`            | Trace a causal chain                  |
| `protean dlq list`                                 | List failed messages                  |
| `protean dlq inspect <id>`                         | Inspect a DLQ message                 |
| `protean dlq replay <id>`                          | Replay a failed message               |
| `protean dlq replay-all --subscription=<name>`     | Replay all failed messages            |
| `protean dlq purge --subscription=<name>`          | Purge DLQ messages                    |
| `protean subscriptions status`                     | Monitor subscription health           |

## Architecture Overview

```
                         ┌──────────────┐
                         │   API Layer  │
                         │  (FastAPI)   │
                         └──────┬───────┘
                                │ domain.process(command)
                         ┌──────▼───────┐
                         │    Domain    │
                         │   Process    │
                         └──────┬───────┘
                                │
                    ┌───────────┼───────────┐
                    ▼           ▼           ▼
             ┌──────────┐ ┌──────────┐ ┌──────────┐
             │ Account  │ │ Transfer │ │  Funds   │
             │ Command  │ │ Command  │ │ Transfer │
             │ Handler  │ │ Handler  │ │   PM     │
             └────┬─────┘ └────┬─────┘ └────┬─────┘
                  │            │            │
                  ▼            ▼            ▼
             ┌──────────┐ ┌──────────┐
             │ Account  │ │ Transfer │
             │Aggregate │ │Aggregate │
             │  (ES)    │ │  (ES)    │
             └────┬─────┘ └────┬─────┘
                  │            │
                  ▼            ▼
         ┌─────────────────────────────┐
         │       Event Store           │
         │  (Memory / MessageDB)       │
         └─────────┬───────────────────┘
                   │ (outbox → broker)
         ┌─────────▼───────────────────┐
         │     Redis Streams           │
         │  (StreamSubscription)       │
         └──┬──────┬──────┬──────┬─────┘
            │      │      │      │
            ▼      ▼      ▼      ▼
       ┌────────┐ ┌────┐ ┌────┐ ┌──────────┐
       │Summary │ │Rpt │ │Feed│ │Compliance│
       │Project.│ │Proj│ │Proj│ │ Handler  │
       └────┬───┘ └──┬─┘ └──┬─┘ └──────────┘
            │        │      │
            ▼        ▼      ▼
       ┌────────────────────────┐
       │   Projection Store     │
       │   (PostgreSQL/Redis)   │
       └────────────────────────┘
```

## What We Built Across 22 Chapters

### Domain Modeling (Part I)

- Event-sourced aggregates with `@apply` handlers
- Domain methods that validate and raise events
- Commands as typed DTOs for external contracts
- Post-invariants for business rule enforcement
- Fluent testing DSL for comprehensive coverage

### Growing the Platform (Part II)

- Projections as read-optimized views
- Event handlers for side effects
- Async processing with Redis and StreamSubscription
- Process managers for cross-aggregate coordination
- Child entities inside aggregates

### Evolution (Part III)

- Event upcasting for schema evolution
- Snapshots for high-volume aggregate performance
- Temporal queries for historical state reconstruction
- Subscribers as anti-corruption layers
- Message enrichment for cross-cutting metadata

### Production Operations (Part IV)

- Fact events for reporting pipelines
- Correlation and causation tracing for auditing
- Dead-letter queue management for failure recovery
- Observatory and Prometheus for monitoring
- Priority lanes for migration isolation

### Mastery (Part V)

- Projection rebuilding from event history
- Event store exploration and querying
- Multi-aggregate projections
- Complete production configuration

## Continue Learning

- **[Guides](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md)**: Each concept in detail
- **[Architecture](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md)**: event sourcing theory and internals
- **[Patterns](https://docs.proteanhq.com/dev/patterns/index.md)**: Aggregate design, idempotent handlers, event versioning
- **[Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md)**: Database, broker, cache, and event store adapters
- **[CLI Reference](https://docs.proteanhq.com/dev/reference/cli/index.md)**: All command-line tools
- **[Testing](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md)**: Advanced testing patterns for event-sourced systems

## Full Source

fidelis.py after chapter 22

```
"""Chapter 22: The Full Picture

Brings together every concept from the Fidelis ES tutorial into a single,
complete domain: event-sourced aggregates, fact events, projections,
projectors, command handlers, event handlers, process managers, and a
production-ready configuration.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    apply,
    handle,
    invariant,
)
from protean.core.projector import on
from protean.exceptions import ValidationError
from protean.fields import DateTime, Float, Identifier, Integer, String
from protean.utils.globals import current_domain

domain = Domain(name="fidelis")


# ---------------------------------------------------------------------------
# Account Aggregate
# ---------------------------------------------------------------------------
class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class DepositMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class WithdrawalMade(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class WithdrawalDeclined(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    transfer_id: Identifier(required=True)
    reason: String(required=True)


class DepositDeclined(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    transfer_id: Identifier(required=True)
    reason: String(required=True)


class AccountClosed(Event, part_of="Account"):
    account_id: Identifier(required=True)
    reason: String()


class Account(Aggregate, event_sourced=True, fact_events=True):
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
        self,
        amount: float,
        reference: str | None = None,
        transfer_id: str | None = None,
    ) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Deposit amount must be positive"]})
        if self.status == "CLOSED":
            if transfer_id is None:
                raise ValidationError({"status": ["Account is closed"]})
            self.raise_(
                DepositDeclined(
                    account_id=str(self.id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Account is closed",
                )
            )
            return
        self.raise_(
            DepositMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
                transfer_id=transfer_id,
            )
        )

    def withdraw(
        self,
        amount: float,
        reference: str | None = None,
        transfer_id: str | None = None,
    ) -> None:
        if amount <= 0:
            raise ValidationError({"amount": ["Withdrawal amount must be positive"]})
        if transfer_id is not None and amount > self.balance:
            self.raise_(
                WithdrawalDeclined(
                    account_id=str(self.id),
                    amount=amount,
                    transfer_id=transfer_id,
                    reason="Insufficient funds",
                )
            )
            return
        self.raise_(
            WithdrawalMade(
                account_id=str(self.id),
                amount=amount,
                reference=reference,
                transfer_id=transfer_id,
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
    def on_withdrawal_declined(self, event: WithdrawalDeclined):
        pass  # A declined withdrawal leaves the balance unchanged

    @apply
    def on_deposit_declined(self, event: DepositDeclined):
        pass  # A declined deposit leaves the balance unchanged

    @apply
    def on_account_closed(self, event: AccountClosed):
        self.status = "CLOSED"


class OpenAccount(Command, part_of=Account):
    account_number: String(required=True)
    holder_name: String(required=True)
    opening_deposit: Float(required=True)


class MakeDeposit(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


class MakeWithdrawal(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)
    reference: String()
    transfer_id: Identifier()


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
            transfer_id=command.transfer_id,
        )
        repo.add(account)

    @handle(MakeWithdrawal)
    def handle_make_withdrawal(self, command: MakeWithdrawal):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.withdraw(
            command.amount,
            reference=command.reference,
            transfer_id=command.transfer_id,
        )
        repo.add(account)

    @handle(CloseAccount)
    def handle_close_account(self, command: CloseAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.close(reason=command.reason)
        repo.add(account)


# ---------------------------------------------------------------------------
# Transfer Aggregate
# ---------------------------------------------------------------------------
class TransferInitiated(Event, part_of="Transfer"):
    transfer_id: Identifier(required=True)
    source_account_id: String(required=True)
    destination_account_id: String(required=True)
    amount: Float(required=True)


class TransferCompleted(Event, part_of="Transfer"):
    transfer_id: Identifier(required=True)


class TransferFailed(Event, part_of="Transfer"):
    transfer_id: Identifier(required=True)
    reason: String(required=True)


class Transfer(Aggregate, event_sourced=True):
    source_account_id: String(max_length=50, required=True)
    destination_account_id: String(max_length=50, required=True)
    amount: Float(required=True)
    status: String(max_length=20, default="INITIATED")

    @classmethod
    def initiate(
        cls,
        source_account_id: str,
        destination_account_id: str,
        amount: float,
    ):
        if amount <= 0:
            raise ValidationError({"amount": ["Transfer amount must be positive"]})
        transfer = cls._create_new()
        transfer.raise_(
            TransferInitiated(
                transfer_id=str(transfer.id),
                source_account_id=source_account_id,
                destination_account_id=destination_account_id,
                amount=amount,
            )
        )
        return transfer

    def complete(self) -> None:
        self.raise_(TransferCompleted(transfer_id=str(self.id)))

    def fail(self, reason: str) -> None:
        self.raise_(TransferFailed(transfer_id=str(self.id), reason=reason))

    @apply
    def on_transfer_initiated(self, event: TransferInitiated):
        self.id = event.transfer_id
        self.source_account_id = event.source_account_id
        self.destination_account_id = event.destination_account_id
        self.amount = event.amount
        self.status = "INITIATED"

    @apply
    def on_transfer_completed(self, event: TransferCompleted):
        self.status = "COMPLETED"

    @apply
    def on_transfer_failed(self, event: TransferFailed):
        self.status = "FAILED"


class InitiateTransfer(Command, part_of=Transfer):
    source_account_id: String(required=True)
    destination_account_id: String(required=True)
    amount: Float(required=True)


class CompleteTransfer(Command, part_of=Transfer):
    transfer_id: Identifier(required=True)


class FailTransfer(Command, part_of=Transfer):
    transfer_id: Identifier(required=True)
    reason: String(required=True)


class TransferCommandHandler(CommandHandler, part_of=Transfer):
    @handle(InitiateTransfer)
    def handle_initiate_transfer(self, command: InitiateTransfer):
        # A missing account raises ObjectNotFoundError before any account changes
        accounts = current_domain.repository_for(Account)
        accounts.get(command.source_account_id)
        accounts.get(command.destination_account_id)

        transfer = Transfer.initiate(
            source_account_id=command.source_account_id,
            destination_account_id=command.destination_account_id,
            amount=command.amount,
        )
        current_domain.repository_for(Transfer).add(transfer)
        return str(transfer.id)

    @handle(CompleteTransfer)
    def handle_complete_transfer(self, command: CompleteTransfer):
        repo = current_domain.repository_for(Transfer)
        transfer = repo.get(command.transfer_id)
        transfer.complete()
        repo.add(transfer)

    @handle(FailTransfer)
    def handle_fail_transfer(self, command: FailTransfer):
        repo = current_domain.repository_for(Transfer)
        transfer = repo.get(command.transfer_id)
        transfer.fail(reason=command.reason)
        repo.add(transfer)


# ---------------------------------------------------------------------------
# Event Handlers
# ---------------------------------------------------------------------------
class ComplianceAlertHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_large_deposit(self, event: DepositMade):
        if event.amount >= 10000:
            print(
                f"  [COMPLIANCE] Large deposit alert: "
                f"${event.amount:.2f} into account {event.account_id}"
            )

    @handle(WithdrawalMade)
    def on_large_withdrawal(self, event: WithdrawalMade):
        if event.amount >= 5000:
            print(
                f"  [COMPLIANCE] Large withdrawal alert: "
                f"${event.amount:.2f} from account {event.account_id}"
            )


class NotificationHandler(EventHandler, part_of=Account):
    @handle(AccountOpened)
    def on_account_opened(self, event: AccountOpened):
        self.id = event.account_id
        print(
            f"  [NOTIFICATION] Welcome, {event.holder_name}! "
            f"Your account {event.account_number} is now active."
        )


# ---------------------------------------------------------------------------
# AccountSummary Projection (from domain events)
# ---------------------------------------------------------------------------
class AccountSummary(Projection):
    """A read-optimized view of account data built from domain events."""

    account_id: Identifier(identifier=True, required=True)
    account_number: String(max_length=20, required=True)
    holder_name: String(max_length=100, required=True)
    balance: Float(default=0.0)
    transaction_count: Integer(default=0)
    last_transaction_at: DateTime()


class AccountSummaryProjector(
    Projector,
    projector_for=AccountSummary,
    aggregates=[Account],
):
    @on(AccountOpened)
    def on_account_opened(self, event: AccountOpened):
        self.id = event.account_id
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


# ---------------------------------------------------------------------------
# AccountReport Projection (from fact events)
# ---------------------------------------------------------------------------
class AccountReport(Projection):
    """A projection built from fact events -- always reflects the latest
    aggregate state without incremental calculations."""

    account_id: Identifier(identifier=True, required=True)
    account_number: String(max_length=20, required=True)
    holder_name: String(max_length=100, required=True)
    balance: Float(default=0.0)
    status: String(max_length=20, default="ACTIVE")
    last_updated: DateTime()


class AccountReportHandler(
    EventHandler,
    part_of=Account,
    stream_category="fidelis::account-fact",
):
    """Maintains the AccountReport projection from Account fact events.

    Fact events carry the complete aggregate state, so the handler
    either creates or fully replaces the projection record on every event.
    """

    @handle("Fidelis.AccountFactEvent.v1")
    def on_account_fact_event(self, event):
        repo = current_domain.repository_for(AccountReport)

        report = repo.get_or_none(event.id)
        if report is None:
            report = AccountReport(
                account_id=event.id,
                account_number=event.account_number,
                holder_name=event.holder_name,
                balance=event.balance,
                status=event.status,
            )
        else:
            report.account_number = event.account_number
            report.holder_name = event.holder_name
            report.balance = event.balance
            report.status = event.status

        repo.add(report)


class ActivityFeed(Projection):
    """A cross-aggregate projection that tracks all account activity,
    including deposits, withdrawals, and completed transfers."""

    entry_id: Identifier(identifier=True, required=True, max_length=255)
    account_id: String(max_length=50, required=True)
    entry_type: String(max_length=30, required=True)
    amount: Float(default=0.0)
    description: String(max_length=255)
    timestamp: DateTime()


class ActivityFeedProjector(
    Projector,
    projector_for=ActivityFeed,
    aggregates=[Account, Transfer],
):
    """Maintains the ActivityFeed by listening to events from both the
    Account and Transfer aggregates."""

    @on(DepositMade)
    def on_deposit_made(self, event: DepositMade):
        entry = ActivityFeed(
            entry_id=event._metadata.headers.id,
            account_id=event.account_id,
            entry_type="deposit",
            amount=event.amount,
            description=f"Deposit: {event.reference or 'no reference'}",
            timestamp=event._metadata.headers.time,
        )
        current_domain.repository_for(ActivityFeed).add(entry)

    @on(WithdrawalMade)
    def on_withdrawal_made(self, event: WithdrawalMade):
        entry = ActivityFeed(
            entry_id=event._metadata.headers.id,
            account_id=event.account_id,
            entry_type="withdrawal",
            amount=event.amount,
            description=f"Withdrawal: {event.reference or 'no reference'}",
            timestamp=event._metadata.headers.time,
        )
        current_domain.repository_for(ActivityFeed).add(entry)

    @on(TransferCompleted)
    def on_transfer_completed(self, event: TransferCompleted):
        entry = ActivityFeed(
            entry_id=event._metadata.headers.id,
            account_id=event.transfer_id,
            entry_type="transfer_completed",
            amount=0.0,
            description=f"Transfer {event.transfer_id} completed",
            timestamp=event._metadata.headers.time,
        )
        current_domain.repository_for(ActivityFeed).add(entry)


# ---------------------------------------------------------------------------
# Process Manager
# ---------------------------------------------------------------------------
class FundsTransferPM(
    ProcessManager,
    stream_categories=["fidelis::transfer", "fidelis::account"],
):
    transfer_id: Identifier()
    source_account_id: String()
    destination_account_id: String()
    amount: Float()
    status: String(default="new")

    @handle(TransferInitiated, start=True, correlate="transfer_id")
    def on_transfer_initiated(self, event: TransferInitiated) -> None:
        self.transfer_id = event.transfer_id
        self.source_account_id = event.source_account_id
        self.destination_account_id = event.destination_account_id
        self.amount = event.amount
        self.status = "withdrawing"

        current_domain.process(
            MakeWithdrawal(
                account_id=self.source_account_id,
                amount=self.amount,
                reference=f"transfer:{self.transfer_id}",
                transfer_id=self.transfer_id,
            )
        )

    @handle(WithdrawalMade, correlate="transfer_id")
    def on_withdrawal_made(self, event: WithdrawalMade) -> None:
        self.status = "depositing"

        current_domain.process(
            MakeDeposit(
                account_id=self.destination_account_id,
                amount=self.amount,
                reference=f"transfer:{self.transfer_id}",
                transfer_id=self.transfer_id,
            )
        )

    @handle(WithdrawalDeclined, correlate="transfer_id")
    def on_withdrawal_declined(self, event: WithdrawalDeclined) -> None:
        self.status = "failing"

        current_domain.process(
            FailTransfer(transfer_id=self.transfer_id, reason=event.reason)
        )

    @handle(DepositMade, correlate="transfer_id")
    def on_deposit_made(self, event: DepositMade) -> None:
        self.status = "completing"

        current_domain.process(CompleteTransfer(transfer_id=self.transfer_id))

    @handle(DepositDeclined, correlate="transfer_id")
    def on_deposit_declined(self, event: DepositDeclined) -> None:
        self.status = "reversing"

        current_domain.process(
            FailTransfer(transfer_id=self.transfer_id, reason=event.reason)
        )

    @handle(TransferCompleted, correlate="transfer_id")
    def on_transfer_completed(self, event: TransferCompleted) -> None:
        self.status = "completed"
        self.mark_as_complete()

    @handle(TransferFailed, correlate="transfer_id", end=True)
    def on_transfer_failed(self, event: TransferFailed) -> None:
        if self.status == "reversing":
            # Return the withdrawn amount to the source account. The deposit
            # carries no transfer_id, so this process manager ignores it.
            current_domain.process(
                MakeDeposit(
                    account_id=self.source_account_id,
                    amount=self.amount,
                    reference=f"reversal:{self.transfer_id}",
                )
            )
        self.status = "failed"


domain.config["logging"]["level"] = "WARNING"
domain.init()


if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"
    with domain.domain_context():
        # Open two accounts
        alice_id = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=10000.00,
            )
        )
        bob_id = domain.process(
            OpenAccount(
                account_number="ACC-002",
                holder_name="Bob Smith",
                opening_deposit=5000.00,
            )
        )
        print(f"Alice's account: {alice_id}")
        print(f"Bob's account: {bob_id}")

        # Direct deposit into Alice's account
        domain.process(
            MakeDeposit(
                account_id=alice_id,
                amount=2000.00,
                reference="bonus",
            )
        )
        print("Alice received $2,000.00 bonus")

        # Verify aggregate state after direct operations
        account_repo = current_domain.repository_for(Account)
        alice = account_repo.get(alice_id)
        bob = account_repo.get(bob_id)
        print(f"\nAlice's balance: ${alice.balance:.2f}")  # 10000 + 2000 = 12000
        print(f"Bob's balance: ${bob.balance:.2f}")  # 5000

        # Verify AccountSummary projection via the read-only view
        alice_summary = current_domain.view_for(AccountSummary).get(alice_id)
        print(
            f"\nAlice summary - Balance: ${alice_summary.balance:.2f}, "
            f"Transactions: {alice_summary.transaction_count}"
        )

        # Verify fact events exist in the event store
        fact_stream = f"{Account.meta_.stream_category}-fact-{alice_id}"
        fact_messages = list(domain.event_store.read_all(fact_stream))
        print(f"\nFact events for Alice: {len(fact_messages)}")
        last_fact = fact_messages[-1].to_domain_object()
        print(
            f"Alice report  - Balance: ${last_fact.balance:.2f}, "
            f"Status: {last_fact.status}"
        )

        # Transfer funds. FundsTransferPM runs the withdrawal, the deposit
        # and the completion.
        transfer_id = domain.process(
            InitiateTransfer(
                source_account_id=alice_id,
                destination_account_id=bob_id,
                amount=3000.00,
            )
        )
        print(f"\nTransfer initiated: {transfer_id}")

        transfer_repo = current_domain.repository_for(Transfer)
        transfer = transfer_repo.get(transfer_id)
        print(f"Transfer status: {transfer.status}")
        alice_after = account_repo.get(alice_id)
        bob_after = account_repo.get(bob_id)
        print(f"Alice's balance: ${alice_after.balance:.2f}")  # 12000 - 3000
        print(f"Bob's balance: ${bob_after.balance:.2f}")  # 5000 + 3000

        assert alice.balance == 12000.00  # 10000 + 2000
        assert bob.balance == 5000.00
        assert alice_summary.balance == 12000.00
        assert alice_summary.transaction_count == 2  # open + deposit
        assert last_fact.balance == 12000.00
        assert len(fact_messages) == 2  # one per state change (open + deposit)
        assert transfer.status == "COMPLETED"
        assert alice_after.balance == 9000.00
        assert bob_after.balance == 8000.00
        print("\nAll checks passed!")
```
