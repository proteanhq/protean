# Command Processing

You submit a command with `domain.process(command)`, and the domain routes it to its one command handler, synchronously or asynchronously.

## Code

The complete implementation is in [assets/submitting_commands/domain.py](../assets/submitting_commands/domain.py).

## Submitting Commands

The examples on this page use this aggregate, command and command handler:

```python
from decimal import Decimal


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="DRAFT")

    def place(self, total_amount):
        self.total_amount = total_amount
        self.status = "PLACED"

class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)


class OrderCommandHandler(CommandHandler, part_of="Order"):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
        )
        order.place(total_amount=command.total_amount)
        domain.repository_for(Order).add(order)
```

Register the handler before `domain.init()`. A handler registered after `init()` is not wired to its command, and `domain.process()` then runs no handler and saves nothing.

Initialize the domain, then build and submit the command inside a domain context. The call takes `asynchronous` as a per-instance override of the domain-wide default:

```python
domain.init()

with domain.domain_context():
    # Submit to domain (uses domain config default)
    command = PlaceOrder(
        order_id="ORD-001",
        customer_id="CUST-123",
        total_amount=99.99,
    )
    domain.process(command)

    # Per-instance override: the handler runs at once, and domain.process() returns when it is done
    command = PlaceOrder(
        order_id="ORD-002",
        customer_id="CUST-123",
        total_amount=49.99,
    )
    domain.process(command, asynchronous=False)

    # Per-instance override: the command is stored in the event store, and a background worker
    # processes it later. Run the worker with `protean server --domain path/to/domain.py`.
    command = PlaceOrder(
        order_id="ORD-003",
        customer_id="CUST-123",
        total_amount=29.99,
    )
    domain.process(command, asynchronous=True)
```

## Processing Modes

### Synchronous Processing

The handler runs at once, and `domain.process()` returns when it is done.

### Asynchronous Processing

The command is stored in the event store, and a background worker processes it later. Run the worker with `protean server --domain path/to/domain.py`.

### Domain-Wide Configuration

`command_processing` in `domain.toml` (or `domain.config["command_processing"]`) sets the default mode for all commands, `"sync"` or `"async"`. The default is `async`.

## Synchronous Command Flow

```
API Controller --> Domain: command (asynchronous=False)
Domain --> Event Store: Store command
Domain --> Command Handler: Process immediately
Command Handler --> Domain: Return result
Domain --> API Controller: Return result
```

## Asynchronous Command Flow

```
API Controller --> Domain: command (asynchronous=True)
Domain --> Event Store: Store with asynchronous=True
Domain --> API Controller: Acknowledge receipt (return immediately)

Later, asynchronously...
Protean Server --> Event Store: Poll for unprocessed commands
Event Store --> Protean Server: Return command
Protean Server --> Command Handler: Process command
```

Under asynchronous processing, a command handler with a stream subscription needs `[outbox] enabled = true`. With `command_processing = "sync"`, `[outbox] enabled = false` is also valid. With the outbox on, `domain.process()` also writes an asynchronous command to the outbox when a stream subscription reads the command's stream category. The outbox processor publishes it to the broker, and the server reads it there. With the outbox off, `domain.process()` raises `ConfigurationError` for such a command and stores nothing.

## Command Handler Association

Commands are routed to handlers via the `@handle` decorator. `OrderCommandHandler` in the first block on this page routes `PlaceOrder` to `handle_place_order`. A command has exactly one handler, while an event can have several.

## Command Metadata

Commands automatically receive metadata:

- **Timestamp**: When the command was created
- **Unique ID**: Set in the headers when the command is processed
- **Type**: Domain name, class name and version, such as `Shop.PlaceOrder.v1`
- **Version**: Schema version from `__version__`
- **Domain metadata**: Processing flags (synchronous/asynchronous)

## Related

- [Command Validation](./command-validation.md): Validation happens before processing
- [Command Inheritance](./command-inheritance.md): Abstract commands
- `command-handler`: Detailed handler patterns
