# Message Tracing

CQRS ES

In event-driven systems, a single user action can trigger a chain of commands and events that cascade across multiple aggregates and handlers. **Message tracing** lets you follow the full causal chain, from the initial request through every command and event it spawns. It uses two identifiers that Protean attaches to every message automatically:

- **`correlation_id`**: A constant identifier shared by *every* message in the chain. It answers: "Which business operation does this message belong to?"
- **`causation_id`**: The `headers.id` of the *immediate parent* message. It answers: "What directly caused this message?"

With the `correlation_id` and the `causation_id`, you can rebuild the full tree of messages for any request to debug it, audit it, or see how the system behaved.

## How It Works

When you submit a command via `domain.process()`, Protean generates a `correlation_id`, a UUID4 hex string of 32 characters. Protean sets `causation_id` to `None`, because this command is the root of the chain. As the command triggers events and those events trigger further commands, both IDs are propagated automatically:

```
PlaceOrder (correlation=a1b2c3d4, causation=None)         <-- root
  +-- OrderPlaced (correlation=a1b2c3d4, causation=cmd-123)
        +-- ReserveInventory (correlation=a1b2c3d4, causation=evt-456)
              +-- InventoryReserved (correlation=a1b2c3d4, causation=cmd-789)
```

Every message shares the same `correlation_id`, while each `causation_id` points to the message that directly caused it.

## Supplying an External Correlation ID

In production, the `correlation_id` often originates outside Protean, from an API gateway, frontend client, or upstream service. You can pass it into `domain.process()`:

```
def place_order(request, items):
    # Accept correlation_id from the HTTP request header
    correlation_id = request.headers.get("X-Correlation-ID")

    domain.process(
        PlaceOrder(customer_id="cust-123", items=items),
        correlation_id=correlation_id,
    )
```

When a `correlation_id` is provided, Protean uses it as-is instead of generating a new one. This lets you trace a request across service boundaries.

If no `correlation_id` is provided, Protean auto-generates one (UUID4 hex, no dashes).

## Where Trace IDs Are Stored

Protean stores the `correlation_id` and the `causation_id` in `DomainMeta`, the domain-specific section of message metadata:

```
{
    "_metadata": {
        "headers": {
            "id": "myapp::order-abc123-0.1",
            "type": "MyApp.OrderPlaced.v1",
            "stream": "myapp::order-abc123",
            "time": "2026-02-22T10:30:00+00:00"
        },
        "domain": {
            "fqn": "myapp.events.OrderPlaced",
            "kind": "EVENT",
            "version": 1,
            "sequence_id": "0.1",
            "correlation_id": "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6",
            "causation_id": "7c2f9e4a-1b3d-4e5f-8a6b-9c0d1e2f3a4b"
        }
    }
}
```

### Accessing Trace IDs in Code

```
def trace_ids(event, message):
    # On a command or event object
    object_ids = (
        event._metadata.domain.correlation_id,
        event._metadata.domain.causation_id,
    )

    # On a deserialized Message
    message_ids = (
        message.metadata.domain.correlation_id,
        message.metadata.domain.causation_id,
    )
    return object_ids, message_ids
```

## Propagation Rules

The trace context flows through all message construction paths:

| Entry point                                     | `correlation_id`                  | `causation_id`         |
| ----------------------------------------------- | --------------------------------- | ---------------------- |
| `domain.process(cmd)`                           | Auto-generated or caller-provided | `None` (root)          |
| `domain.process(cmd, correlation_id="ext-123")` | `"ext-123"`                       | `None` (root)          |
| Command handler raises event                    | Inherited from command            | Command's `headers.id` |
| Event handler processes new command             | Inherited from event              | Event's `headers.id`   |

Protean passes the IDs on through its global context (`g.message_in_context`), which the engine sets before invoking each handler. The `correlation_id` carries through in both synchronous and asynchronous processing modes. The `causation_id` of a command sent from an event handler differs between them. With asynchronous processing it is the event's `headers.id`, as the table shows. With synchronous processing the event handler runs inside the original command's handler, so the new command records that original command as its cause.

## Relationship to W3C TraceParent

Protean maintains two distinct tracing layers:

| Layer                   | Location                                     | Purpose                                    | Format           |
| ----------------------- | -------------------------------------------- | ------------------------------------------ | ---------------- |
| **Domain tracing**      | `DomainMeta.correlation_id` + `causation_id` | Protean-internal causation chain           | Flexible strings |
| **Distributed tracing** | `MessageHeaders.traceparent`                 | External tool integration (Jaeger, Zipkin) | W3C hex format   |

The domain metadata carries `correlation_id` and `causation_id`. When OpenTelemetry is enabled, Protean's command, handler, Unit of Work and outbox spans record `correlation_id` as the attribute `protean.correlation_id`. Handler, Unit of Work and outbox spans also record `causation_id` as `protean.causation_id`. A span leaves an attribute out when it has no ID to record, such as when no message is in context or an outbox batch mixes IDs. The `traceparent` header holds a trace ID, a parent span ID and a sampled flag, and carries neither ID. `causation_id` holds a Protean message ID, such as the event ID `"myapp::order-abc123-0.1"` or a command's 36-character UUID4. Neither format fits W3C's 16-hex-char `parent_id`.

## Using Trace IDs in the Test DSL

The [test DSL](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md) supports correlation IDs for verifying trace propagation. Pass the same `correlation_id` to each `process()` call to group the commands under one business operation. Each call still starts its own causation chain, with `causation_id=None` on its command:

```
from protean.testing import given


def place_and_reserve():
    result = given(Order).process(
        PlaceOrder(customer_id="cust-1", items=[{"sku": "BOOK-1", "qty": 2}]),
        correlation_id="checkout-42",
    )
    assert result.events.types == [OrderPlaced]

    # Group the next command under the same correlation_id
    result.process(
        ReserveInventory(order_id=result.aggregate.id),
        correlation_id="checkout-42",
    )
    return result
```

## Traversing the Causation Chain Programmatically

The event store provides three methods for traversing causation chains in code. These are inspection/debugging utilities that operate on the event store directly.

### Walking up: `trace_causation()`

Given a message, walk **up** the causation chain to the root command:

```
def show_causation(message_id, some_message):
    store = domain.event_store

    # From a message ID string, such as "myapp::order-abc123-0.1"
    chain = store.trace_causation(message_id)

    # From a Message object
    chain = store.trace_causation(some_message)

    # chain = [root_command, ..., target_message]
    for msg in chain:
        print(
            f"{msg.metadata.headers.type} (caused by {msg.metadata.domain.causation_id})"
        )
    return chain
```

The result is a list of `Message` objects ordered root-first, target-last. The root command (with `causation_id=None`) is always the first element, and the target message is always the last.

### Walking down: `trace_effects()`

Given a message, walk **down** to find everything it caused:

```
def show_effects(store, command_id):
    # All downstream effects (recursive)
    effects = store.trace_effects(command_id)

    # Only direct children (one level)
    direct = store.trace_effects(command_id, recursive=False)
    return effects, direct
```

Effects are returned in chronological order (by `global_position`). The target message itself is **not** included in the result.

### Building the full tree: `build_causation_tree()`

For a complete picture of a business operation, build the full causation tree from a `correlation_id`:

```
from protean.infra import CausationNode


def show_tree(store, correlation_id):
    root: CausationNode | None = store.build_causation_tree(correlation_id)

    if root:
        print(f"{root.kind} {root.message_type}")  # e.g., "COMMAND App.PlaceOrder.v1"
        for child in root.children:
            print(f"  {child.kind} {child.message_type}")
```

`CausationNode` is a dataclass with these attributes:

| Attribute         | Type                  | Description                           |
| ----------------- | --------------------- | ------------------------------------- |
| `message_id`      | `str`                 | The message's `headers.id`            |
| `message_type`    | `str`                 | The fully-qualified message type      |
| `kind`            | `str`                 | `"EVENT"` or `"COMMAND"`              |
| `stream`          | `str`                 | The stream name                       |
| `time`            | \`str                 | None\`                                |
| `global_position` | \`int                 | None\`                                |
| `children`        | `list[CausationNode]` | Child messages caused by this message |

Returns `None` if no messages exist for the given `correlation_id`.

## Inspecting Traces via CLI

The `protean events` CLI commands support a `--trace` flag to display correlation and causation IDs alongside event data:

```
# Read events with trace context
protean events read "myapp::order-abc123" --trace --domain=myapp

# Search events with trace context
protean events search --type=OrderPlaced --trace --domain=myapp
```

To follow an entire causal chain by correlation ID:

```
# Tree view (default): shows parent-child causation structure
protean events trace "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6" --domain=myapp

# Flat table view: chronological list with trace columns
protean events trace "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6" --flat --domain=myapp
```

The default tree view reconstructs the parent-child causation relationships and displays them as an indented tree:

```
CMD App.PlaceOrder.v1 (7c2f9e4a-1b3d-4e5f-8a6b-9c0d1e2f3a4b) @ 2026-02-22 10:30:00
├── EVT App.OrderPlaced.v1 (myapp::order-abc123-0.1) @ 2026-02-22 10:30:00
│   └── CMD App.ReserveInventory.v1 (3e8d1c6b-5a4f-4b2e-9d7c-0f1a2b3c4d5e) @ 2026-02-22 10:30:01
│       └── EVT App.InventoryReserved.v1 (myapp::inventory-inv456-0.1) @ 2026-02-22 10:30:02

Causation tree: 4 message(s) for correlation ID 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6'
```

Use `--flat` for a chronological table view when you need exact positions and timestamps.

See [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) for the complete CLI reference.

## Outbox Integration

When events are committed to the outbox (for reliable message delivery), the `correlation_id` and `causation_id` are denormalized into the outbox record for efficient querying. Each database provider has its own outbox repository, looked up by the provider's name. Protean has no public method for this lookup yet, so the example calls the internal `_get_outbox_repo()`, which may change between releases:

```
def find_outbox_records(correlation_id, message_id):
    outbox_repo = domain._get_outbox_repo("default")

    # Find all outbox messages for a business operation
    by_correlation = outbox_repo.find_by_correlation_id(correlation_id)

    # Find all messages caused by a specific message
    by_causation = outbox_repo.find_by_causation_id(message_id)

    return by_correlation, by_causation
```

Querying the outbox by `correlation_id` and `causation_id` helps you build operational dashboards and debug delivery issues.

______________________________________________________________________

See also

**Complete guide:** [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): End-to-end guide covering HTTP headers, OTEL span attributes, Observatory traces, structured logging, and cross-service propagation.

**Related guide:** [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md): Automatically add custom metadata (user context, tenant ID, audit data) to every event and command via enricher hooks.

**Pattern:** [Message Tracing in Event-Driven Systems](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Design considerations, when to use external vs generated IDs, and multi-service tracing strategies.

**Reference:** [`protean events trace`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md): CLI command for following causal chains.

**Internals:** [Causation Chain Traversal](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/#causation-chain-traversal): Algorithm details for the traversal methods.

**API:** [EventStore](https://docs.proteanhq.com/dev/api/ports/event-store/#eventstore) and [CausationNode](https://docs.proteanhq.com/dev/api/ports/event-store/#causationnode): Auto-generated API reference for `trace_causation`, `trace_effects`, `build_causation_tree`, and the tree node.

**Concept:** [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): Real-time tracing and monitoring with the Protean Observatory.
