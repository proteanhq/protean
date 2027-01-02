# Commands

CQRS ES

Here is how to define a command, submit it for processing, and control when it runs. To learn what a command is, see [Commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md).

## Define a command

Subclass `Command`, and name the aggregate that the command changes in `part_of`:

```
from datetime import UTC, datetime

from protean import Aggregate, Command, Domain
from protean.fields import field

publishing = Domain(name="Publishing")


def utc_now():
    return datetime.now(UTC)


class PublishArticle(Command, part_of="Article"):
    article_id: str
    published_at: datetime = field(default_factory=utc_now)


class Article(Aggregate):
    article_id: str
    published_at: datetime = field(default_factory=utc_now)
```

Pass `part_of` the aggregate class, or its name as a string when the aggregate comes later in the module.

Give each field a plain value or a value object as its type. When a command carries a group of values, declare a value object with the fields the command needs:

```
# fragment
class OrderLine(ValueObject):
    sku: str
    quantity: int


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    lines: list[OrderLine]
```

`OrderId` is the shared type of the order's identity, such as `type OrderId = str`. `lines` has no default, so the command requires it and refuses `[]`.

A field whose type names an entity or an aggregate raises `IncorrectUsageError` when the class statement runs. The check reads unions, type arguments such as `list[Item]`, and type aliases. A quoted name raises once it resolves, when the class statement runs or at `domain.init()`. To carry the data of an entity, see [Carry entity data in a value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects).

A command cannot change after you create it. Create a new command to send other values.

The Command reference lists every class keyword. [Read legacy payloads leniently](https://docs.proteanhq.com/dev/guides/evolving-events/#read-legacy-payloads-leniently) covers `lenient`.

## Submit a command

Create the command, and pass it to `domain.process()`. Protean finds its [command handler](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md):

```
In [1]: command = PublishArticle(article_id="1")

In [2]: publishing.process(command)
```

In a web application, create and submit the command in the API endpoint, from the data of the request.

The Domain.process reference lists every argument, what the call returns, and the exceptions it raises.

## Handle a command at once or later

Pass `asynchronous` to choose for one command:

```
def process_now(command):
    # Process synchronously (default is based on domain configuration)
    return domain.process(command, asynchronous=False)


def process_later(command):
    # Process asynchronously
    return domain.process(command, asynchronous=True)
```

To choose for every command, set `command_processing` in `domain.toml`:

```
command_processing = "sync"  # or "async"
```

Or set it in code:

```
# fragment
# Configure default command processing as synchronous
domain.config["command_processing"] = "sync"  # or "async"
```

An `event_processing` setting makes the same choice for events:

```
# fragment
# Domain-wide configuration
domain.config["command_processing"] = "sync"  # or "async"
domain.config["event_processing"] = "async"  # or "sync"


# Per-command control
def place_now(command):
    # Handle this command at once, even in an "async" domain
    return domain.process(command, asynchronous=False)
```

[Protean handles a command at once or later](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/#commands-are-handled-at-once-or-later) compares the two modes.

In a `"sync"` domain, a command that you submit inside a Unit of Work with `asynchronous=True` runs after the commit. [`command_processing`](https://docs.proteanhq.com/dev/reference/configuration/#command_processing) states the default, and what each setting does with the `asynchronous` argument. [Recording the result of a call](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/#recording-the-result-of-a-call) uses a deferred command.

## Run the server for later commands

Start the Protean server to handle the commands that wait:

```
protean server --domain path/to/domain.py
```

The [CLI documentation](https://docs.proteanhq.com/dev/reference/cli/index.md) lists the options of the command.

The server reads commands from the event store or from a broker, as [`default_subscription_type`](https://docs.proteanhq.com/dev/reference/server/configuration/index.md) sets. [The server reads waiting commands from the event store or a broker](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/#the-server-reads-waiting-commands-from-the-event-store-or-a-broker) describes both paths.

When you use a broker, follow these rules:

- Set `enabled = true` under [`[outbox]`](https://docs.proteanhq.com/dev/guides/server/outbox/#enable-the-outbox). The outbox publishes an asynchronous command when a `stream` subscription reads the command's stream category. With the outbox off, `domain.process()` raises `ConfigurationError` for such a command and stores nothing.
- Set `default_subscription_type = "stream"` under `[server]` in a process that submits a command and has no command handler for its stream category. When the configuration of that process chooses `event_store` for the category, the command gets no outbox row, and a `stream` handler in another process never receives it.
- Give every command handler of an aggregate the same subscription type. Command handlers in one stream category share one subscription, and it takes its settings from the first handler registered.
- Submit the command again when `domain.process()` raises `TransactionError` outside a Unit of Work. The write to the outbox failed, and the server never runs the stored command.

## Stop a repeated submission from running twice

The examples from here on use this `Order` aggregate and its commands:

```
from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Sales")
domain.config["command_processing"] = "sync"


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[str] = field(default_factory=list)


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    items: list[str]


class ReserveStock(Command, part_of=Order):
    order_id: OrderId


class ChargeCard(Command, part_of=Order):
    order_id: OrderId
```

1. Configure a Redis connection in `domain.toml`. Without one, Protean accepts the key and does not check for a repeat:

   ```
   [idempotency]
   redis_url = "redis://localhost:6379/5"
   ttl = 86400       # Seconds an accepted or success entry lives
   error_ttl = 60    # Seconds an error entry lives
   ```

1. Choose a key that identifies the request, and pass it with the command. Send the same key when you retry the request:

   ```
   def place_order(order_id, items):
       return domain.process(
           PlaceOrder(order_id=order_id, items=items),
           idempotency_key="req-abc-123",
       )
   ```

A repeated key returns the result of the first submission when that one succeeded or waits for the server, and the handler does not run again. When the first submission raised an error, a repeat runs the handler again.

The store keeps the result as JSON. When a handler returns a value that JSON cannot hold, such as a `set`, the store logs a warning and records no result, and a retry with the same key runs the handler again.

To learn that a submission is a repeat, pass `raise_on_duplicate=True`:

```
from protean.exceptions import DuplicateCommandError


def place_order_once(order_id, items):
    try:
        domain.process(
            PlaceOrder(order_id=order_id, items=items),
            idempotency_key="req-abc-123",
            raise_on_duplicate=True,
        )
    except DuplicateCommandError as exc:
        original_result = exc.original_result
        return original_result
```

A handler reads the key from the command's metadata:

```
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        # In a handler, the key is accessible via metadata
        key = command._metadata.headers.idempotency_key

        order = Order(order_id=command.order_id, items=command.items)
        current_domain.repository_for(Order).add(order)
        return key
```

The [`idempotency` section](https://docs.proteanhq.com/dev/reference/configuration/#idempotency) lists the settings and their defaults. The [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md) pattern covers the checks that a handler and a subscription make.

## Set a deadline

Give a command a deadline when it is of no use after some time, such as a card charge for a checkout session that expires. Protean does not run a command whose deadline has passed.

Pass an absolute `deadline` or a relative `timeout`. Passing both raises `IncorrectUsageError`:

```
from datetime import UTC, datetime, timedelta


def charge_by_deadline():
    # Absolute deadline
    return domain.process(
        ChargeCard(order_id="ord-42"),
        deadline=datetime.now(UTC) + timedelta(seconds=30),
    )


def charge_within_timeout():
    # Relative timeout, converted to an absolute deadline at submission,
    # so it survives queue delays
    return domain.process(ChargeCard(order_id="ord-42"), timeout=timedelta(seconds=30))
```

A handler reads the deadline from the command's metadata:

```
class PaymentCommandHandler(CommandHandler, part_of=Order):
    @handle(ChargeCard)
    def charge_card(self, command: ChargeCard):
        deadline = command._metadata.headers.deadline
        # Charge the card here. This example hands the deadline back.
        return deadline
```

A command that this handler submits gets the same deadline, unless the call sets its own:

```
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        # ReserveStock inherits PlaceOrder's deadline automatically
        current_domain.process(ReserveStock(order_id=command.order_id))
```

An event carries no deadline, so a command that an event handler submits gets only a [default deadline](#default-deadlines). Pass a deadline in that call when the command needs another.

### Handle an expired command

With `asynchronous=False`, catch `CommandExpiredError`:

```
from protean.exceptions import CommandExpiredError


def process_before(cmd, past_deadline):
    try:
        domain.process(cmd, asynchronous=False, deadline=past_deadline)
    except CommandExpiredError as exc:
        # The expired command's type string, and the deadline it missed
        return exc.command_type, exc.deadline
```

For commands that the server handles, set an alert on the `protean.command.expired` metric. The server skips an expired command and raises nothing to the caller. The [`CommandExpiredError` reference](https://docs.proteanhq.com/dev/reference/exceptions/#commandexpirederror) states what happens in each mode, and the [Expiring Stale Commands](https://docs.proteanhq.com/dev/patterns/expiring-stale-commands/index.md) pattern helps you choose a deadline.

### Set a default deadline

Set `timeout` on a command handler to give its commands a deadline:

```
# Per-handler default (seconds or a timedelta)
class OrderCommandHandler(CommandHandler, part_of=Order, timeout=30):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        # A PlaceOrder sent with no deadline gets one 30 seconds out
        return command._metadata.headers.deadline
```

To cover every command in the domain, set `command_default_timeout` in `domain.toml`:

```
command_default_timeout = 30  # Seconds
```

[`command_default_timeout`](https://docs.proteanhq.com/dev/reference/configuration/#command_default_timeout) states the order in which Protean looks for a deadline.

______________________________________________________________________

See also

**Concept overview:** [Commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md): The role of commands as immutable DTOs expressing intent.

**Related guides:**

- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md): Processing commands and persisting state changes.
- [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md): An alternative for synchronous use cases.

**Patterns:**

- [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md): Ensuring commands can be safely retried without side effects.
- [Expiring Stale Commands](https://docs.proteanhq.com/dev/patterns/expiring-stale-commands/index.md): Choosing which commands need a deadline.
