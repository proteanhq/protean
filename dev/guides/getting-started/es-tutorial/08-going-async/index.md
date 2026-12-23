# Chapter 8: Going Async with the Server

Processing everything synchronously was fine for development. But in production, a slow compliance check should not block the deposit response. Now we configure Redis as the message broker, Message DB as the event store, and SQLite as the database, and start the Protean server for asynchronous processing.

## The Outbox Pattern

When an aggregate raises events, they need to reach event handlers and projectors reliably. Protean uses the **outbox pattern**:

1. When the Unit of Work commits, Protean appends the events to the **event store**, then commits a row for each event to the **outbox table** in the database. If the process stops between the two writes, the server adds the missing outbox rows for recent events from the event store when it starts. [The event store is the durable anchor](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/#the-event-store-is-the-durable-anchor) describes the order of the two writes.
1. The **outbox processor** reads from the outbox table and publishes events to Redis Streams.
1. **StreamSubscriptions** consume from Redis Streams and dispatch to handlers.

This guarantees **at-least-once delivery**. Events are never lost, even if Redis is temporarily unavailable.

## Installing the Adapters

Redis, Message DB and SQLite each come with an extra:

```
pip install "protean[shell,redis,message-db,sqlite]"
```

## Configuration

Create a `domain.toml` file in your project directory, next to `fidelis.py`:

```
event_processing = "async"
command_processing = "async"

[databases.default]
provider = "sqlite"
database_uri = "sqlite:///fidelis.db"

[brokers.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/0}"

[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://message_store@localhost:5433/message_store}"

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

- **`event_processing = "async"`** and **`command_processing = "async"`**: Events and commands go to the server instead of being processed inline. They are top-level keys, so they come before the first `[table]` header.
- **`databases.default`**: A SQLite file, `fidelis.db`, holds the outbox table and the `AccountSummary` projection. Your script and the server run as separate processes and both read this file.
- **`brokers.default`**: Redis is the message broker. The Redis broker reads its address from `URI`.
- **`event_store`**: Message DB stores the events and commands, so every process sees the same streams.
- **`default_subscription_type = "stream"`**: Use `StreamSubscription` (Redis Streams with consumer groups) for each handler that does not set its own type. This setting also turns on the outbox.
- **`enable_dlq = true`**: Failed messages go to a dead-letter queue instead of being lost.

## Starting Docker Services

Start Redis and Message DB:

```
docker run -d --name fidelis-redis -p 6379:6379 redis:7-alpine
docker run -d --name fidelis-message-db -p 5433:5432 ethangarofolo/message-db:1.3.1
```

Message DB listens on port 5433, the port in `database_uri`. Set `REDIS_URL` or `MESSAGE_DB_URL` to use other addresses.

Then create the outbox and projection tables in `fidelis.db`:

```
$ protean db setup --domain fidelis
Database tables created successfully.
```

## Reading Commands from the Event Store

Protean stores every async command in the event store. The command handler in this chapter reads its commands from there:

```
# fragment
class AccountCommandHandler(
    CommandHandler, part_of=Account, subscription_type="event_store"
):
```

`subscription_type="event_store"` overrides `default_subscription_type` for this handler. The other handlers and the projector keep the `StreamSubscription` default. A command handler that keeps the default gets its commands through the outbox and Redis Streams, as events do.

## Starting the Server

The Protean server is a long-running process that reads commands from the event store and events from Redis Streams, and dispatches them to handlers. Start it in one terminal:

```
protean server --domain fidelis
```

The `WARNING` log level in `fidelis.py` keeps the server quiet. Set `PROTEAN_LOG_LEVEL=INFO` to see the engine log one line for each subscription it starts, then `engine.started`:

```
$ PROTEAN_LOG_LEVEL=INFO protean server --domain fidelis
2026-12-22T03:39:15.088833Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=fidelis.ComplianceAlertHandler
2026-12-22T03:39:15.089137Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=fidelis.NotificationHandler
2026-12-22T03:39:15.089198Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=commands:fidelis::account:command
2026-12-22T03:39:15.089580Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=fidelis.AccountSummaryProjector-fidelis::account
2026-12-22T03:39:15.089626Z [info     ] engine.outbox_processor_started [protean.server.engine] causation_id= correlation_id= processor=outbox-processor-default-to-default
2026-12-22T03:39:15.089669Z [info     ] engine.started                 [protean.server.engine] broker_subscription_count=0 causation_id= correlation_id= outbox_enabled=True subscription_count=4
...
```

Each handler on a `StreamSubscription` gets its own **consumer group** in Redis. This means:

- Each handler maintains its own read position
- Multiple instances of the same handler can run in parallel (horizontal scaling)
- A slow handler does not block other handlers
- Failed messages are retried automatically before moving to the DLQ

## Sending Commands Asynchronously

With async processing enabled, `domain.process()` does not run the handler. It stores the command in the event store, in the aggregate's command stream, and returns the command's position in that stream:

```
# fragment
if __name__ == "__main__":
    domain.init()
    with domain.domain_context():
        position = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        print(f"OpenAccount stored at position {position}")
```

With the server running, run the script in a second terminal:

```
$ python fidelis.py
OpenAccount stored at position 0
```

The server reads the stored command and dispatches it to `AccountCommandHandler`. The handler raises `AccountOpened`, the outbox processor publishes it to Redis, and `NotificationHandler` prints in the server's terminal:

```
  [NOTIFICATION] Welcome, Alice Johnson! Your account ACC-001 is now active.
```

## How StreamSubscription Works

```
                 Unit of Work commit
                  │               │
         ┌────────▼────┐   ┌──────▼──────┐
         │ Event Store │   │   Outbox    │
         │ (Message DB)│   │ (fidelis.db)│
         └─────────────┘   └──────┬──────┘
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

|               | StreamSubscription                | EventStoreSubscription                                             |
| ------------- | --------------------------------- | ------------------------------------------------------------------ |
| **Backed by** | Redis Streams                     | Event store directly                                               |
| **Delivery**  | At-least-once via consumer groups | At-least-once via position tracking                                |
| **DLQ**       | Built-in                          | Failed-position stream, managed with `protean eventstore dlq`      |
| **Retries**   | Configurable with backoff         | In a periodic recovery pass (`max_retries`, `retry_delay_seconds`) |
| **Use for**   | Production handlers               | Projections, replay, debugging                                     |

[Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md) compares the two in full.

## What We Built

- **Redis** as the message broker, **Message DB** as the event store and **SQLite** as the database, configured in `domain.toml`.
- The **outbox pattern** for reliable event delivery.
- **StreamSubscription** with consumer groups, retries, and DLQ.
- An `EventStoreSubscription` for the command handler.
- The **Protean server** (`protean server`) for async processing.
- An understanding of how events flow from the aggregate through the outbox to Redis Streams to handlers.

In the next chapter, we will add account-to-account transfers, a multi-aggregate workflow that needs a process manager.

## Full Source

fidelis.py after chapter 8

```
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


class AccountCommandHandler(
    CommandHandler, part_of=Account, subscription_type="event_store"
):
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


domain.config["logging"]["level"] = "WARNING"


if __name__ == "__main__":
    domain.init()
    with domain.domain_context():
        position = domain.process(
            OpenAccount(
                account_number="ACC-001",
                holder_name="Alice Johnson",
                opening_deposit=1000.00,
            )
        )
        print(f"OpenAccount stored at position {position}")
```

domain.toml after chapter 8

```
event_processing = "async"
command_processing = "async"

[databases.default]
provider = "sqlite"
database_uri = "sqlite:///fidelis.db"

[brokers.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/0}"

[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://message_store@localhost:5433/message_store}"

[server]
default_subscription_type = "stream"
messages_per_tick = 100

[server.stream_subscription]
blocking_timeout_ms = 100
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

## Next

[Chapter 9: Transferring Funds →](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/09-transferring-funds/index.md)
