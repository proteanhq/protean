# Command Idempotency

## The Problem

In a DDD/CQRS system, commands express an intention to change state. In distributed systems, the same intention can arrive more than once:

- **Network retries**: A client times out waiting for a response and retransmits the request, even though the original was processed successfully.
- **Broker redelivery**: A message broker delivers a command to a handler, but the handler crashes before acknowledging it. The broker redelivers.
- **Subscription replay**: The server restarts and the event store subscription resumes from a position slightly behind where processing actually reached.
- **User behavior**: A user double-clicks a submit button, or refreshes a page that triggers a POST.
- **Saga retries**: A process manager retries a compensating command after a transient failure in a downstream service.

In all of these cases, the system receives what is logically the *same command* multiple times. Without idempotency, each delivery produces additional state changes, duplicate orders, double charges, extra emails.

**Command idempotency** means that processing the same command more than once produces the same observable effect as processing it exactly once. The system arrives at the same state regardless of how many times the command is delivered.

______________________________________________________________________

## Idempotency Keys

An idempotency key is a unique token that identifies a specific **request**, not a specific data shape or entity. The key tells a retry apart from a new request that carries the same data.

Consider two calls that look identical:

```
# fragment
# First call: user adds 3 units of product X
domain.process(AddItemToCart(cart_id="c-1", product_id="X", quantity=3))

# Second call: user intentionally adds 3 more units
domain.process(AddItemToCart(cart_id="c-1", product_id="X", quantity=3))
```

These have the same payload, the same entity identifier, but they are **two different requests**. The user genuinely wants 6 units total. If a system deduplicates based on the command's data, it discards the second request and reports no error.

Now consider a retry of the same request:

```
# fragment
# First attempt: network timeout, client didn't get the response
domain.process(AddItemToCart(cart_id="c-1", product_id="X", quantity=3))

# Retry of the SAME attempt: client re-sends because it didn't get a response
domain.process(AddItemToCart(cart_id="c-1", product_id="X", quantity=3))
```

Same payload, same entity, and now they are truly the **same request**. The system should process it only once.

The payload alone cannot distinguish these scenarios. Only the caller knows whether a submission is a retry or a new intent. This is why the idempotency key must come from the caller.

### Protean's Design: Caller-Provided Keys

Protean follows the model established by Stripe and other well-designed APIs: the idempotency key is a **header-level field provided by the caller**, not derived from the command payload.

```
# fragment
# Each request gets a unique idempotency key from the API layer.
# Retries of the same request reuse the same key.
domain.process(
    AddItemToCart(cart_id="c-1", product_id="X", quantity=3),
    idempotency_key="req-abc-123",
)
```

The key is stored in the command's metadata headers (`command._metadata.headers.idempotency_key`), not in the command's payload fields. This keeps the command's domain data clean. The idempotency key is infrastructure, not business data.

**When no key is provided**, `domain.process()` treats every call as a unique request. No submission-level deduplication occurs. This is deliberate: auto-deriving keys from command data creates false positives that silently break legitimate operations.

### Where Keys Come From

In practice, idempotency keys originate at the system boundary, the API layer, the message consumer, or the saga coordinator:

```
# fragment
from fastapi import Header


# In a FastAPI endpoint
@app.post("/carts/{cart_id}/items")
async def add_item(
    cart_id: str,
    request: AddItemRequest,
    # FastAPI reads the client's Idempotency-Key header into this argument.
    # The API layer can also generate one key per request.
    idempotency_key: str | None = Header(default=None),
):
    result = domain.process(
        AddItemToCart(
            cart_id=cart_id,
            product_id=request.product_id,
            quantity=request.quantity,
        ),
        idempotency_key=idempotency_key,
    )
    return {"status": "accepted", "position": result}
```

```
# fragment
# In a saga / process manager
@handle(PaymentConfirmed)
def on_payment_confirmed(self, event: PaymentConfirmed):
    # Use a deterministic key derived from the triggering event
    # so that retries of the same event produce the same key.
    current_domain.process(
        ShipOrder(order_id=event.order_id),
        idempotency_key=f"ship-for-payment-{event._metadata.headers.id}",
    )
```

______________________________________________________________________

## Protean's Approach: Three-Layer Idempotency

Protean provides command idempotency through three independent, complementary layers. Each layer provides value on its own. Together they form defense in depth.

```
Layer 3: Handler-Level Idempotency
         Developer patterns for business-level safety

Layer 2: Subscription-Level Deduplication
         Redis-backed check before async handler dispatch

Layer 1: Submission-Level Deduplication
         Redis-backed check in domain.process()
```

### Layer 1: Submission-Level Deduplication

When a caller provides an idempotency key, `domain.process()` checks a Redis-backed idempotency cache before doing any work.

#### How It Works

```
domain.process(command, idempotency_key="req-123")
    │
    ▼
┌─────────────────────────────┐
│ Check Redis:                │
│ idempotency:req-123 exists? │
└──────────┬──────────────────┘
           │
     ┌─────┴─────┐
     │           │
   Found      Not found
 (accepted or    │
   success)      │
     │           ▼
     │    ┌──────────────┐
     │    │ Append to    │
     │    │ event store  │
     │    └──────┬───────┘
     │           │
     │           ▼
     │    ┌──────────────┐
     │    │ Process      │
     │    │ (sync/async) │
     │    └──────┬───────┘
     │           │
     │     ┌─────┴──────┬─────────────┐
     │     │            │             │
     │  Handler      Stored for    Handler
     │  succeeds     a worker      fails
     │     │            │             │
     │     ▼            ▼             ▼
     │  Record       Record        Record
     │  success      accepted      error, and
     ▼                             allow a retry
  Return
  cached result
```

An entry has one of three statuses, named in `protean.utils.idempotency`:

| Status     | Written by                                                                                                                                                                                                                          | Layer 1 on a repeat submission       | Layer 2 on delivery                                   |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ | ----------------------------------------------------- |
| `accepted` | `domain.process()`, when it stores an async command for a worker. With `command_processing = "sync"`, a command that has a local handler is a sync command, even with `asynchronous=True`                                           | Duplicate: returns the stored result | Runs the handler                                      |
| `success`  | `domain.process()` after a sync handler succeeds, or the subscription after an async handler succeeds or after it skips an expired async command, or `protean eventstore dlq replay` after the replay of a command handler succeeds | Duplicate: returns the stored result | Skips the command handler                             |
| `error`    | `domain.process()` after a sync handler fails, or after a command that waits for the caller's Unit of Work to commit expires                                                                                                        | Processes the command again          | Does not apply. The subscription skips a sync command |

1. **Cache hit (status `accepted` or `success`)**: Return the cached result immediately. For sync commands, this is the handler's return value. For async commands, this is the event store position. The caller sees exactly the same response as the original submission. The store keeps the result as JSON, so a sync handler called with an idempotency key should return a JSON-serializable value, such as an identifier or a count, and not an aggregate. When the result is not JSON-serializable, the store logs a warning that names the key and does not record the result, so a retry with the same key runs the command again.
1. **Cache miss or `error` entry**: Enrich the command and append it to the event store. A sync command then runs its handler, and the result is recorded as `success`. An async command waits for a worker, and its position is recorded as `accepted`.
1. **Processing failure**: The command is in the event store but processing failed. The Redis entry is either absent or marked as `error`. The caller receives the exception and can safely retry with the same idempotency key. The retry runs every step again from the start.

#### Duplicate Behavior

By default, Protean **silently acknowledges** duplicate submissions. The caller receives the same result as the first submission. This is critical for retry safety: a client retrying a failed network request should not get an error because the first attempt actually succeeded.

When explicit feedback is needed, callers can opt into raising an exception:

```
# fragment
from protean.exceptions import DuplicateCommandError

# Default: silent acknowledgment (retry-safe)
result = domain.process(
    AddItemToCart(cart_id="c-1", product_id="X", quantity=3),
    idempotency_key="req-abc",
)

# Retry with same key: returns the same result silently
result_again = domain.process(
    AddItemToCart(cart_id="c-1", product_id="X", quantity=3),
    idempotency_key="req-abc",
)
assert result == result_again

# Explicit duplicate detection when the caller needs to know
try:
    domain.process(
        AddItemToCart(cart_id="c-1", product_id="X", quantity=3),
        idempotency_key="req-abc",
        raise_on_duplicate=True,
    )
except DuplicateCommandError as exc:
    # exc carries the original result for inspection
    original_result = exc.original_result
```

#### Without an Idempotency Key

When no key is provided, Layer 1 is bypassed entirely. Every call to `domain.process()` appends to the event store and proceeds with handling. This behavior suits internal framework use, such as saga-generated commands whose caller manages idempotency at a higher level. It also suits commands that handler-level patterns already protect.

### Layer 2: Subscription-Level Deduplication

The Protean server engine processes asynchronous commands through event store subscriptions or stream subscriptions. An event store subscription tracks its read position in the stream so it knows where to resume after a restart. A stream subscription acknowledges each message to the broker.

Neither is sufficient alone. If the server processes a command but crashes before it saves the position or acknowledges the message, the command is delivered again.

To stop a redelivered command from running twice, Layer 2 checks the same Redis idempotency cache that Layer 1 writes to. When the command handler's subscription picks up a command for processing:

1. If the command carries an idempotency key, check Redis.
1. If found with status `success`, skip the handler, then advance the position or acknowledge the message.
1. If not found, or found with status `accepted`, process the message via the handler. An `accepted` entry means that no successful run is recorded yet.
1. When the handler succeeded, or the command expired before it ran, record the key as `success`. An `accepted` entry keeps its result, so a repeat submission still returns what `domain.process()` returned. With no `accepted` entry, an event store subscription records the command's position in its stream as the result, and a stream subscription records no result.

An event store subscription advances its position before step 4, whether or not the handler succeeded. If the server stops between the two, the entry stays `accepted` until its TTL ends. The command has run or expired, and a repeat submission still counts as a duplicate.

A stream subscription acknowledges the message after step 4. If the server stops between the two, the broker delivers the message again and step 2 skips the handler.

An event handler that reads `$all` also receives commands. Its event store subscription does not check or record the key, so the event handler and the command handler each receive the command.

For commands **without** idempotency keys, Layer 2 relies on the stored position or the acknowledgement alone.

#### What This Protects Against

- Server crash between handler execution and position persistence, or between handler execution and acknowledgement.
- Position update interval gaps (position is written periodically, not after every single message).
- Any scenario where the subscription replays messages that were already successfully processed.

### Layer 3: Handler-Level Idempotency

Layers 1 and 2 provide framework-level deduplication for commands that carry idempotency keys. Layer 3 is about making the handler logic itself resilient to duplicates. This matters in several situations:

- Commands submitted without idempotency keys (Layer 1 is bypassed).
- A fresh deployment or Redis data loss (Layers 1 and 2 have no history).
- Defense-in-depth: even with framework dedup, a well-designed handler should not produce corrupt state if called twice.

Handler-level idempotency falls into two categories: operations that are **naturally idempotent** and those that require **explicit protection**.

______________________________________________________________________

## Developer Patterns

### Natural Idempotency: Set-Based Operations

Commands that overwrite state rather than accumulate it are inherently idempotent. "Set the email to X" produces the same result whether executed once or ten times.

```
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Users")


type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str


class UpdateEmail(Command, part_of=User):
    user_id: UserId = field(identifier=True)
    new_email: str


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(UpdateEmail)
    def update_email(self, command: UpdateEmail) -> None:
        repo = current_domain.repository_for(User)
        user = repo.get(command.user_id)
        user.email = command.new_email
        repo.add(user)
        # Naturally idempotent: setting email to the same value
        # produces the same aggregate state.
```

This is the simplest and most common pattern. If you can design your commands as set-based operations, you get idempotency for free.

**More examples of naturally idempotent commands:**

- `UpdateAddress`: Replaces the address
- `SetPreference`: Overwrites a preference value
- `AssignRole`: Assigns a role (assigning the same role twice is a no-op)
- `RenameProduct`: Replaces the product name

### Create Operations: Check-Then-Act

Commands that create new aggregates can use existence checks:

```
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Orders")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[str] = field(default_factory=list)
    total: float | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = field(identifier=True)
    items: list[str] = field(default_factory=list)
    total: float | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        repo = current_domain.repository_for(Order)

        # If the order already exists, this command was already handled.
        # `repo.get` raises ObjectNotFoundError when there is no such order.
        try:
            repo.get(command.order_id)
            return command.order_id
        except ObjectNotFoundError:
            pass

        order = Order(
            order_id=command.order_id,
            items=command.items,
            total=command.total,
        )
        repo.add(order)
        return order.order_id
```

This pattern relies on the command carrying the aggregate's identity (the `order_id`), which is a best practice in Protean: generate identities early, ideally at the client.

### Additive Operations: Track Processed Commands

Commands that add items, increment counters, or accumulate state need explicit deduplication. Processing them twice would produce incorrect state.

With idempotency keys, the approach this page recommends, the framework deduplicates additive commands at Layers 1 and 2. But as defense-in-depth, or when keys aren't available, the handler can track processed commands on the aggregate:

```
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Carts")


type CartId = str


class Cart(Aggregate):
    cart_id: CartId = auto(identifier=True)
    product_id: str | None = None
    quantity: int = 0
    processed_commands: list[str] = field(default_factory=list)

    def add_item(self, product_id: str, quantity: int) -> None:
        self.product_id = product_id
        self.quantity += quantity


class AddItemToCart(Command, part_of=Cart):
    cart_id: CartId = field(identifier=True)
    product_id: str
    quantity: int


class CartCommandHandler(CommandHandler, part_of=Cart):
    @handle(AddItemToCart)
    def add_item(self, command: AddItemToCart) -> None:
        repo = current_domain.repository_for(Cart)
        cart = repo.get(command.cart_id)

        # Check the command's idempotency key (if present) against
        # a set of recently processed keys stored on the aggregate
        idempotency_key = command._metadata.headers.idempotency_key
        if idempotency_key and idempotency_key in cart.processed_commands:
            return  # Already processed

        cart.add_item(command.product_id, command.quantity)

        if idempotency_key:
            cart.processed_commands.append(idempotency_key)

        repo.add(cart)
```

The `processed_commands` field on the aggregate serves as a bounded set of recently processed command keys. For aggregates with high command volume, this set can be pruned periodically (keeping only the last N entries or entries within a time window).

### Event-Sourced Aggregates: Expected Version Alone Does Not Stop Duplicates

Event-sourced aggregates in Protean use optimistic concurrency. A handler loads the aggregate at some version, raises new events, and adds it back to the repository. When the unit of work commits, the event store checks that the aggregate's stream is still at the version the handler loaded. If another copy of the command committed in between, the versions differ and the commit raises `ExpectedVersionError`.

```
from protean import Aggregate, Command, CommandHandler, Domain, Event, apply, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Banking")


type BankAccountId = str


class AccountOpened(Event, part_of="BankAccount"):
    account_id: BankAccountId


class MoneyDeposited(Event, part_of="BankAccount"):
    account_id: BankAccountId
    amount: float


class DepositMoney(Command, part_of="BankAccount"):
    account_id: BankAccountId
    amount: float


class BankAccount(Aggregate, event_sourced=True):
    account_id: BankAccountId = auto(identifier=True)
    balance: float = 0.0

    @classmethod
    def open(cls, account_id: str) -> "BankAccount":
        account = cls(account_id=account_id)
        account.raise_(AccountOpened(account_id=account_id))
        return account

    @apply
    def on_opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.balance = 0.0

    @apply
    def on_deposited(self, event: MoneyDeposited) -> None:
        self.balance += event.amount


class BankAccountCommandHandler(CommandHandler, part_of=BankAccount):
    @handle(DepositMoney)
    def deposit(self, command: DepositMoney) -> None:
        repo = current_domain.repository_for(BankAccount)
        account = repo.get(command.account_id)

        account.raise_(
            MoneyDeposited(
                account_id=command.account_id,
                amount=command.amount,
            )
        )
        repo.add(account)
```

The version check alone does not stop a duplicate. When two copies run at the same time, both load the same version, the first commits, and the second fails its commit. A command handler then retries the second copy, because [version conflict auto-retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry) runs unless [`[server.version_retry]`](https://docs.proteanhq.com/dev/reference/configuration/#version-retry) turns it off. The retry loads the newer version, the check passes, and the deposit is applied a second time. A copy that arrives after the first one has committed takes the same path without any conflict. For both cases, pair the aggregate with an idempotency key (Layers 1 and 2), or track processed command keys on the aggregate as in the additive pattern above.

The unit of work raises the conflict when it commits, after the handler method returns. A `try`/`except ExpectedVersionError` inside the handler never sees it. The error says only that another write came first, not that it was the same command. Swallowing it would also drop a different command that happened to collide, so leave conflicts to the version retry. The error reaches the caller only when the retries run out or `version_retry` is turned off.

### Cross-Aggregate Commands

When a command changes multiple aggregates through events, follow one key principle: **each aggregate is independently responsible for its own idempotency**.

The command handler modifies only the primary aggregate. Downstream aggregates are modified through event handlers, each in its own transaction.

Layer 2 does not cover those event handlers. It checks the idempotency key, and events do not carry the key of the command that raised them. An event subscription relies on its stored position alone, so a redelivered event runs the handler again. Make the event handler idempotent itself, as described in [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md).

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Transfers")


type AccountId = str


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)
    balance: float = 0.0
    debited_transfers: list[str] = field(default_factory=list)
    credited_transfers: list[str] = field(default_factory=list)

    def debit(self, amount: float, transfer_id: str, to_account: str) -> None:
        # The source account remembers which transfers it has sent, so a
        # repeated TransferMoney debits it and raises MoneyDebited only once.
        if transfer_id in self.debited_transfers:
            return
        self.balance -= amount
        self.debited_transfers.append(transfer_id)
        self.raise_(
            MoneyDebited(
                transfer_id=transfer_id,
                from_account=self.account_id,
                to_account=to_account,
                amount=amount,
            )
        )

    def credit(self, amount: float, transfer_id: str) -> None:
        # The target account remembers which transfers it has received,
        # so a redelivered MoneyDebited event credits it only once.
        if transfer_id in self.credited_transfers:
            return
        self.balance += amount
        self.credited_transfers.append(transfer_id)


class MoneyDebited(Event, part_of=Account):
    transfer_id: str
    from_account: AccountId
    to_account: AccountId
    amount: float


class TransferMoney(Command, part_of=Account):
    transfer_id: str = field(identifier=True)
    from_account: AccountId
    to_account: AccountId
    amount: float


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(TransferMoney)
    def transfer(self, command: TransferMoney) -> None:
        repo = current_domain.repository_for(Account)
        source = repo.get(command.from_account)

        # Only the source account is modified by the command handler
        source.debit(
            command.amount,
            transfer_id=command.transfer_id,
            to_account=command.to_account,
        )
        repo.add(source)

        # The MoneyDebited event triggers an event handler that credits
        # the target account in its own transaction.


class CreditTargetAccount(EventHandler, part_of=Account):
    @handle(MoneyDebited)
    def credit_target(self, event: MoneyDebited) -> None:
        repo = current_domain.repository_for(Account)
        target = repo.get(event.to_account)
        target.credit(event.amount, transfer_id=event.transfer_id)
        repo.add(target)
```

### External Side Effects

External side effects (sending emails, calling payment APIs, posting to third-party services) cannot be made idempotent by the framework alone. You must make these side effects idempotent yourself.

#### Pattern: Status Flag

Track whether the side effect has already occurred:

```
# fragment
@handle(SendWelcomeEmail)
def send_welcome(self, command: SendWelcomeEmail):
    repo = current_domain.repository_for(User)
    user = repo.get(command.user_id)

    if user.welcome_email_sent:
        return  # Side effect already occurred

    email_service.send_welcome(user.email)

    user.welcome_email_sent = True
    repo.add(user)
```

#### Pattern: Pass-Through Idempotency Key

Many external APIs support idempotency keys natively (Stripe, payment processors, notification services). Pass the command's idempotency key through:

```
# fragment
@handle(ChargeCard)
def charge_card(self, command: ChargeCard):
    stripe.PaymentIntent.create(
        amount=command.amount,
        currency="usd",
        idempotency_key=command._metadata.headers.idempotency_key,
    )
```

This makes retries safe end-to-end. The same idempotency key that protects the command at Protean's layer also protects the external API call. If the charge already went through, Stripe returns the existing result instead of charging again.

#### Pattern: Outbox for Side Effects

For side effects that must survive crashes, use the outbox pattern. Instead of performing the side effect directly in the handler, raise an event. The outbox stores the event in the same transaction as the aggregate and delivers it at least once, with retries. The consumer of the event performs the side effect, so that consumer has to be idempotent:

```
# fragment
@handle(SendWelcomeEmail)
def send_welcome(self, command: SendWelcomeEmail):
    repo = current_domain.repository_for(User)
    user = repo.get(command.user_id)

    # Raise an event instead of calling the email service directly.
    # The outbox delivers the event at least once, so the consumer
    # that sends the email has to be idempotent.
    user.raise_(WelcomeEmailRequested(
        user_id=user.user_id,
        email=user.email,
    ))
    repo.add(user)
```

______________________________________________________________________

## What Happens on Failure

A critical edge case: the command is appended to the event store, but processing fails. What should happen on retry?

### Synchronous Processing

The caller submitted a command with an idempotency key and `asynchronous=False`. The command was stored in the event store, but the handler threw an exception. The caller receives the error.

On retry (same idempotency key):

- Redis has no `accepted` or `success` entry for this key. The failed handler left an `error` entry, which does not count as a duplicate.
- The framework treats this as a fresh submission: appends to the event store again and re-invokes the handler.
- If the handler succeeds this time, the result is cached in Redis and returned.

The duplicate command in the event store is harmless. Both copies are marked as processed synchronously, and the subscription skips commands that were already handled inline.

### Asynchronous Processing

The command was stored in the event store, its key was recorded as `accepted`, and a position was returned. The subscription picks it up, but the handler fails.

- The subscription advances its position past the failed message (to avoid blocking subsequent messages).
- A stream subscription retries the message, up to `max_retries`, with a fixed `retry_delay_seconds` between attempts. An event store subscription retries on its recovery passes. See [Classify async processing errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/#transient-errors-let-the-framework-retry) for how each subscription type counts and spaces its retries.
- If a retry succeeds, the subscription records the key as `success`.
- If all retries are exhausted, a stream subscription moves the message to its dead-letter stream, unless [`enable_dlq`](https://docs.proteanhq.com/dev/reference/server/configuration/#streamsubscription-options) is off. An event store subscription instead marks the position exhausted in the event store's dead-letter queue.

The key keeps its `accepted` entry while the retries run, and also after they are exhausted. Until the entry's TTL ends:

- A retry by the caller with the same idempotency key is a duplicate. Layer 1 returns the position of the first submission and stores no second copy.
- The command runs again only when a subscription retries or redelivers it, or when an operator replays it from the dead-letter queue. To submit it again sooner, the caller needs a new idempotency key.

When an operator replays the command handler from the event store's dead-letter queue and the replay succeeds, replay records the key as `success`. A replay that fails does not change the key's entry.

______________________________________________________________________

## Choosing the Right Pattern

| Scenario                               | Recommended Approach                                                                                                 |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Any command from an API endpoint       | Provide an idempotency key at the API layer. Framework handles dedup.                                                |
| Overwriting a field (set email)        | Naturally idempotent. Key optional but recommended.                                                                  |
| Creating a new aggregate               | Key + check-then-act in handler as defense-in-depth.                                                                 |
| Adding items / incrementing counters   | **Key required.** Framework dedup is essential; additive ops are not naturally safe.                                 |
| Event-sourced aggregate mutations      | **Key required.** The version retry re-runs a conflicting copy, so expected version alone does not stop a duplicate. |
| Commands from sagas / process managers | Derive key from the triggering event's ID for deterministic dedup.                                                   |
| Sending emails, calling external APIs  | Key + pass-through to external service's own idempotency mechanism.                                                  |
| Side effects that must survive crashes | Key + an event through the outbox (delivered at least once) + an idempotent consumer of the event.                   |

### When to Provide Idempotency Keys

The short answer: **always, for commands that originate from system boundaries (API endpoints, message consumers, saga coordinators).**

Idempotency keys are the only reliable way to distinguish a retry from a new request. Without a key, the framework cannot help with submission-level or subscription-level deduplication. Handler-level patterns still work, but they require more effort from the developer and are less reliable for additive operations.

The only case where omitting a key is reasonable is for purely internal commands where the calling code already guarantees exactly-once delivery, or where the command is naturally idempotent (set-based operations).

______________________________________________________________________

## How the Layers Work Together

Consider a `PlaceOrder` command flowing through the system:

**API Layer**: The client sends a POST to `/orders` with header `Idempotency-Key: req-abc`. The endpoint calls `domain.process(PlaceOrder(...), idempotency_key="req-abc")`.

**Layer 1 (Submission)**: `domain.process()` checks Redis for `idempotency:req-abc`. Not found. It enriches the command (setting `_metadata.headers.idempotency_key = "req-abc"`), appends to the event store, and processes synchronously. The handler creates the order and returns the order's identifier. The framework caches `{status: "success", result: "ord-42"}` in Redis for the configured `ttl` and returns the identifier to the caller.

**Client retries**: The client didn't receive the response (network issue) and retries with the same `Idempotency-Key: req-abc`. `domain.process()` checks Redis, finds the `success` entry, and returns the cached identifier immediately. No event store write, no handler invocation. The client sees the same response as if the first call had succeeded normally.

**Layer 2 (Subscription)**: Had the endpoint passed `asynchronous=True` in a domain with `command_processing = "async"`, `domain.process()` would have cached `{status: "accepted", result: <position>}` and returned the position. The subscription picks up the command from the event store or the broker, reads the idempotency key from its metadata headers and checks Redis. The `accepted` entry does not stop it, so it invokes the handler and then changes the status to `success`. If the same command is delivered again, the subscription finds `success` and skips it.

**Layer 3 (Handler)**: Even if Redis were empty (fresh deployment, data loss), the handler's check-then-act logic (does `ord-42` already exist?) provides the final safety net. The order is created exactly once.

Each layer catches what the others miss. No single layer needs to be perfect.

______________________________________________________________________

## Configuration

Idempotency behavior is configured in `domain.toml`:

```
[idempotency]
# Redis connection for the idempotency cache.
# Without it, Layers 1 and 2 do nothing.
redis_url = "${REDIS_URL}"

# Seconds an accepted or success entry lives.
# After this period, the same key can be reused.
ttl = 86400

# Seconds an error entry lives.
error_ttl = 60
```

The [`idempotency` section](https://docs.proteanhq.com/dev/reference/configuration/#idempotency) of the configuration reference gives each default.

The same settings can be made in code before the domain initializes. Here the Redis URL comes from the `REDIS_URL` environment variable, and the store stays off when the variable is unset:

```
import os

from protean import Aggregate, Command, CommandHandler, Domain

domain = Domain(name="Carts")

# Without a Redis URL the idempotency store is off: Layers 1 and 2 do nothing.
domain.config["idempotency"]["redis_url"] = os.environ.get("REDIS_URL")
domain.config["idempotency"]["ttl"] = 86400
domain.config["idempotency"]["error_ttl"] = 60
```

______________________________________________________________________

Related reading

**Concepts:**

- [Commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md): Commands as intent to change state.
- [Command Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md): Processing commands and persisting state.

**Guides:**

- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Defining commands, idempotency keys, and processing modes.
- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md): Handler definition and idempotency handling.
