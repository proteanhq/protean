# Chapter 8: Going Async with the Server

Processing everything synchronously was fine for development. But in production, a slow compliance check should not block the deposit response. Now we configure Redis as the message broker, enable the outbox pattern for reliable delivery, and start the Protean server for asynchronous event processing.

## The Outbox Pattern

When an aggregate raises events, they need to reach event handlers and projectors reliably. Protean uses the **outbox pattern**:

1. When the Unit of Work commits, events are written to both the **event store** and an **outbox table** atomically.
1. The **outbox processor** reads from the outbox table and publishes events to Redis Streams.
1. **StreamSubscriptions** consume from Redis Streams and dispatch to handlers.

This guarantees **at-least-once delivery**. Events are never lost, even if Redis is temporarily unavailable.

## Installing the Redis Adapter

The Redis broker comes with the `redis` extra:

```
pip install "protean[shell,redis]"
```

## Configuration

Create a `domain.toml` file in your project directory:

```
[brokers.default]
provider = "redis"
url = "${REDIS_URL|redis://localhost:6379/0}"

event_processing = "async"
command_processing = "async"
enable_outbox = true

[event_store]
provider = "memory"

[server]
default_subscription_type = "stream"
messages_per_tick = 100

[server.stream_subscription]
blocking_timeout_ms = 100
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

Key settings:

- **`brokers.default.provider = "redis"`**: Use Redis as the message broker.
- **`event_processing = "async"`**: Events flow through the broker instead of being processed inline.
- **`enable_outbox = true`**: Reliable delivery via the outbox pattern.
- **`default_subscription_type = "stream"`**: Use `StreamSubscription` (Redis Streams with consumer groups) for all handlers.
- **`enable_dlq = true`**: Failed messages go to a dead-letter queue instead of being lost.

## Starting Docker Services

You need Redis running:

```
docker run -d --name fidelis-redis -p 6379:6379 redis:7-alpine
```

Or use Protean's Docker Compose (if available):

```
make up
```

## Starting the Server

The Protean server is a long-running process that polls Redis Streams and dispatches messages to handlers:

```
$ protean server --domain=fidelis
Starting Protean Engine...
Registered subscriptions:
  AccountCommandHandler -> fidelis::account:command (StreamSubscription)
  AccountSummaryProjector -> fidelis::account (StreamSubscription)
  ComplianceAlertHandler -> fidelis::account (StreamSubscription)
  NotificationHandler -> fidelis::account (StreamSubscription)
Engine running. Press Ctrl+C to stop.
```

Each handler gets its own **consumer group** in Redis. This means:

- Each handler maintains its own read position
- Multiple instances of the same handler can run in parallel (horizontal scaling)
- A slow handler does not block other handlers
- Failed messages are retried automatically before moving to the DLQ

## How StreamSubscription Works

```
                    ┌─────────────┐
                    │ Event Store │
                    └──────┬──────┘
                           │ (events written)
                    ┌──────▼──────┐
                    │   Outbox    │
                    └──────┬──────┘
                           │ (outbox processor publishes)
                    ┌──────▼──────┐
                    │Redis Stream │
                    │(fidelis::   │
                    │  account)   │
                    └──┬───┬───┬──┘
                       │   │   │ (consumer groups)
           ┌───────────┘   │   └───────────┐
    ┌──────▼──────┐ ┌──────▼──────┐ ┌──────▼──────┐
    │  Projector  │ │ Compliance  │ │Notification │
    │  Consumer   │ │  Consumer   │ │  Consumer   │
    │   Group     │ │   Group     │ │   Group     │
    └─────────────┘ └─────────────┘ └─────────────┘
```

Each consumer group reads independently. If the compliance handler is slow, the projector and notification handler continue at full speed.

## StreamSubscription vs. EventStoreSubscription

|               | StreamSubscription                | EventStoreSubscription              |
| ------------- | --------------------------------- | ----------------------------------- |
| **Backed by** | Redis Streams                     | Event store directly                |
| **Delivery**  | At-least-once via consumer groups | At-least-once via position tracking |
| **DLQ**       | Built-in                          | Not yet available                   |
| **Retries**   | Configurable with backoff         | None                                |
| **Use for**   | Production handlers               | Development, projections            |

For production systems, **StreamSubscription is the recommended choice**. It provides consumer groups, automatic retries, dead-letter queues, and horizontal scaling.

## Sending Commands Asynchronously

With async processing enabled, `domain.process()` does not run the handler. It stores the command in the event store, in the aggregate's command stream, and returns:

```
# fragment
def queue_deposit(account_id: str) -> None:
    # This returns immediately: the command is queued
    domain.process(
        MakeDeposit(account_id=account_id, amount=500.00, reference="paycheck")
    )
```

The server reads the stored command and dispatches it to the command handler.

## What We Built

- **Redis** as the message broker with `domain.toml` configuration.
- The **outbox pattern** for reliable event delivery.
- **StreamSubscription** with consumer groups, retries, and DLQ.
- The **Protean server** (`protean server`) for async processing.
- An understanding of how events flow from the aggregate through the outbox to Redis Streams to handlers.

The system is now truly asynchronous. In the next chapter, we will add account-to-account transfers. A multi-aggregate workflow that requires a process manager.

## Full Source

ch08.py, 315 lines

```
"""Chapter 8: Going Async -- The Server

This chapter is about configuration and running the Protean server
for asynchronous event processing. The Python file contains the full
domain setup, while the server is started via the CLI:

    protean server --domain fidelis.domain

The domain.toml configuration is shown below as a reference.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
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
        account.deposit(command.amount, reference=command.reference)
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


class ComplianceAlertHandler(EventHandler, part_of=Account):
    @handle(DepositMade)
    def on_large_deposit(self, event: DepositMade):
        if event.amount >= 10000:
            print(
                f"  [COMPLIANCE] Large deposit alert: "
                f"${event.amount:.2f} into account {event.account_id}"
            )


class NotificationHandler(EventHandler, part_of=Account):
    @handle(AccountOpened)
    def on_account_opened(self, event: AccountOpened):
        self.id = event.account_id
        print(
            f"  [NOTIFICATION] Welcome, {event.holder_name}! "
            f"Your account {event.account_number} is now active."
        )

    @handle(WithdrawalMade)
    def on_large_withdrawal(self, event: WithdrawalMade):
        if event.amount >= 5000:
            print(
                f"  [NOTIFICATION] Large withdrawal alert: "
                f"${event.amount:.2f} from account {event.account_id}"
            )


class AccountSummary(Projection):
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




def queue_deposit(account_id: str) -> None:
    # This returns immediately: the command is queued
    domain.process(
        MakeDeposit(account_id=account_id, amount=500.00, reference="paycheck")
    )




# ---------------------------------------------------------------
# domain.toml — place this file alongside your domain module
# ---------------------------------------------------------------
#
# [event_store]
# provider = "message_db"
# database_uri = "postgresql://message_store@localhost:5433/message_store"
#
# [broker]
# provider = "redis"
# redis_url = "redis://localhost:6379/0"
#
# [databases.default]
# provider = "postgresql"
# database_uri = "postgresql://postgres:postgres@localhost:5432/fidelis"
#
# [server]
# # Number of async workers for event/command processing
# workers = 4
#
# ---------------------------------------------------------------
# Start the server with:
#
#   protean server --domain fidelis.domain
#
# Start the observatory dashboard with:
#
#   protean observatory --domain fidelis.domain
#
# ---------------------------------------------------------------
```

## Next

[Chapter 9: Transferring Funds →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/09-transferring-funds/index.md)
