# Troubleshooting

This page lists common problems and shows how to debug each one. For error classification patterns in production, see [Classify Async Processing Errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/index.md).

The examples on this page use a small order domain:

The order domain these examples use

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
    Subscriber,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="Sales")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    total: float | None = field(min_value=0, default=None)
    status: str = "new"

    def place(self):
        self.status = "placed"
        self.raise_(OrderPlaced(order_id=self.order_id))  # Required




class OrderPlaced(Event, part_of=Order):
    order_id: OrderId


class PlaceOrder(Command, part_of=Order):
    customer_id: str
```

______________________________________________________________________

## Command is accepted but nothing happens

**Symptoms:** `domain.process()` returns without error, but the aggregate isn't created or updated.

**Check 1: Is there a handler registered?**

```
def registered_handler():
    # Call this in a test or shell, after domain.init()
    with domain.domain_context():
        handlers = domain.command_handler_for(PlaceOrder(customer_id="cust-1"))
        print(handlers)  # Should show your handler class
        return handlers
```

If `domain.command_handler_for()` returns `None`, the domain has no handler registered for the command. Verify:

- The handler is declared as `class ...(CommandHandler, part_of=YourAggregate)`
- The handler file is inside the domain's discovery path
- `domain.init()` was called after registration

**Check 2: Is the handler actually persisting?**

Command handlers must explicitly save via the repository:

```
# fragment
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(customer_id=command.customer_id)
        order.place()
        # This line is required -- without it, nothing is persisted
        current_domain.repository_for(Order).add(order)
```

**Check 3: Is event processing set to sync for tests?**

In tests, events are processed asynchronously by default. If your test expects immediate side effects, configure sync processing:

```
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"
```

`DomainFixture` does not change these settings. Set them before you call its `setup()`, as the `conftest.py` in [Fixtures and patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md) does.

______________________________________________________________________

## Event handler doesn't fire

**Symptoms:** An aggregate raises an event, but the event handler's method is never called.

**Check 1: Is the event raised inside the aggregate?**

Events must be raised with `self.raise_()` inside an aggregate method:

```
# fragment
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    total: float | None = field(min_value=0, default=None)
    status: str = "new"

    def place(self):
        self.status = "placed"
        self.raise_(OrderPlaced(order_id=self.order_id))  # Required
```

Creating an event object does nothing. It must be raised.

**Check 2: Is the handler wired to the right aggregate?**

```
# fragment
# The handler must declare part_of matching the event's aggregate
class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced): ...
```

If the event belongs to `Order` but the handler says `part_of=Customer`, it won't receive the event.

**Check 3: Is event processing async?**

In production, events flow through the outbox and are processed by the server. In tests, set `event_processing = "sync"` or use the Engine in test mode:

```
from protean.server import Engine


def process_pending_messages():
    engine = Engine(domain=domain, test_mode=True)
    engine.run()
```

______________________________________________________________________

## "No domain context" errors

**Symptoms:** A `UserWarning` that starts with `Working outside of domain context.`, followed by an `AttributeError` whose message starts with `No active domain context: cannot access '<name>' on current_domain.` `<name>` is the domain attribute the call tried to read, such as `repository_for`, `config` or `databases`. Protean warns first, then the call fails because there is no current domain to read from.

**Cause:** Protean operations require an active domain context on the current thread. This is usually set up by middleware (FastAPI) or fixtures (tests).

**Fix for FastAPI:**

```
from fastapi import FastAPI

from protean.integrations.fastapi import DomainContextMiddleware

app = FastAPI()

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)
```

**Fix for tests:**

```
import pytest


@pytest.fixture(autouse=True)
def domain_context(test_domain):
    with test_domain.domain_context():
        yield
```

**Fix for scripts or CLI tools:**

```
def all_orders():
    with domain.domain_context():
        repo = domain.repository_for(Order)
        orders = repo.query.all()
    return orders
```

______________________________________________________________________

## Projection is empty or stale

**Symptoms:** Querying a projection returns no results or outdated data, even though events have been raised.

**Check 1: Is the projector registered?**

```
# fragment
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    status: str | None = None


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced):
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(order_id=event.order_id, status="placed")
        )
```

Verify the projector is declared as a subclass of `Projector`, uses `projector_for` pointing to the projection class, and lists the aggregates whose events it handles in `aggregates`.

**Check 2: Are events flowing?**

In tests, ensure sync processing is active or run the engine:

```
from protean.server import Engine


def process_pending_messages():
    engine = Engine(domain=domain, test_mode=True)
    engine.run()
```

**Check 3: Is the projection database set up?**

Projections backed by a database need schema setup:

```
def create_tables():
    with domain.domain_context():
        domain.setup_database()
```

______________________________________________________________________

## Subscriber doesn't receive messages

**Symptoms:** External messages are published to the broker, but the subscriber's `__call__` method is never invoked.

**Check 1: Is the stream name correct?**

The subscriber's `stream` must match the broker stream/topic being published to:

```
# fragment
class OrderSubscriber(Subscriber, stream="external_orders"):
    def __call__(self, payload: dict): ...
```

**Check 2: Is the broker configured?**

Verify your `domain.toml` has a broker configured:

```
[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"
```

**Check 3: Is the server running?**

Subscribers are processed by the Protean server, not inline. Start it with:

```
protean server --domain .
```

For tests, use test mode to process messages synchronously.

______________________________________________________________________

## Aggregate validation errors

**Symptoms:** `ValidationError` when creating or updating an aggregate.

**Debugging approach:**

```
from protean.exceptions import ValidationError


def show_validation_errors():
    with domain.domain_context():
        try:
            Order(customer_id="", total=-5)
        except ValidationError as e:
            print(e.messages)
            # {'customer_id': ['String should have at least 1 character. To accept an empty value, set `min_length=0` on the field'],
            #  'total': ['Input should be greater than or equal to 0']}
```

The `messages` dict maps field names to lists of error strings. When a field validator raises a dict, each of its keys is joined to the field name with a dot: `{"code": ["has x"]}` raised on a field named `address` gives `{'address.code': ['has x']}`. The codes the validators raised are in `codes`. Common causes:

- **Missing required fields:** A field with no default must be provided. The exceptions are the added `id`, an `auto()` field, a `timestamp()` field and a field with [`init=False`](https://docs.proteanhq.com/dev/reference/fields/arguments/#init)
- **Invariant violations:** `@invariant.post` checks run after every mutation
- **Value object validation:** Embedded value objects validate their own constraints

`messages` is not always a dict

Field validation always produces the `dict[str, list[str]]` above, so code handling *that* can index it safely. But `ValidationError` carries whatever it was raised with. An aggregate method, a domain service method or a handler is free to raise `ValidationError("Order is already shipped")`. Then `messages` is a plain `str`. When code raises `ValidationError` with a list, `messages` is a `list[str]`. (An `@invariant` check is different: it must raise the dict form.) If your blanket `except ValidationError` block calls `e.messages.items()`, that call fails on a `str` or a `list[str]`.

```
# fragment
except ValidationError as e:
    if isinstance(e.messages, dict):
        for field, errors in e.messages.items():
            ...
    else:  # a str or a list[str] raised by domain code
        ...
```

______________________________________________________________________

## Message tracing and debugging event chains

When a command triggers a chain of events and handlers, use Protean's built-in tracing to follow the full causal chain.

**From the CLI:**

```
# Trace a specific correlation ID
protean events trace <correlation_id> --domain .
```

**Programmatically:**

```
def causation_tree(correlation_id):
    with domain.domain_context():
        tree = domain.event_store.build_causation_tree(correlation_id)
        # Returns a CausationNode: the command, with its events as .children
    return tree
```

**Supply correlation IDs from API boundaries:**

```
from fastapi import Request


@app.post("/orders")
async def create_order(request: Request, payload: dict):
    request_id = request.headers.get("X-Request-Id")
    current_domain.process(
        PlaceOrder(**payload),
        correlation_id=request_id,  # Thread through the chain
    )
```

`DomainContextMiddleware` already uses the `X-Correlation-ID` header, or `X-Request-ID` when that is missing, as the default correlation ID. Pass `correlation_id` yourself when the ID comes from somewhere else, or when it must win over an `X-Correlation-ID` header.

See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) for the full guide.

______________________________________________________________________

## Common CLI debugging commands

```
# Check subscription status and lag
protean subscriptions status --domain .

# Inspect the broker dead letter queue (stream and broker subscriptions)
protean dlq list --domain .

# List exhausted positions (event-store subscriptions, the default)
protean eventstore dlq list --domain .

# View the event history of an aggregate
protean events history --aggregate Order --id <aggregate_id> --domain .

# Launch the observatory dashboard
protean observatory --domain .
```

______________________________________________________________________

## Tests pass locally but fail in CI

**Common causes:**

1. **Missing Docker services:** Broker/database tests need Redis, PostgreSQL, etc. Use `make up` or configure CI to start services.
1. **Async timing:** Tests relying on async processing may need explicit engine runs. Use `engine.run()` in test mode rather than `time.sleep()`.
1. **Database state leakage:** Ensure each test starts clean. The `DomainFixture` gives each test a clean database, but custom fixtures might not.
1. **Port conflicts:** If multiple CI jobs run in parallel, broker/database ports may collide. Use unique port mappings per job.

______________________________________________________________________

## Getting more help

- Check the [patterns](https://docs.proteanhq.com/dev/patterns/index.md) for architectural guidance
- Review the [API reference](https://docs.proteanhq.com/dev/reference/api/index.md) for detailed method signatures
- File issues at [github.com/proteanhq/protean](https://github.com/proteanhq/protean/issues)
