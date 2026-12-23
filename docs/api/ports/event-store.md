# EventStorePort

Event store interface for event-sourced persistence. Every event store adapter
(Memory, MessageDB, etc.) implements `EventStorePort`, and `domain.event_store`
is the `EventStore` service that calls it.

See [Event Store Adapters](../../reference/adapters/eventstore/index.md) for
concrete adapter configuration, and
[Write an Event-Store Adapter](../../guides/write-an-adapter/event-store.md)
for a worked adapter that implements this Port.

---

## EventStorePort

The `typing.Protocol` every event store adapter implements. The `EventStore`
service builds the event store's reads, writes, aggregate loading and
snapshots on these members.

::: protean.port.event_store.EventStorePort
    options:
      show_root_heading: false

---

## EventStoreCapabilities

The guarantees an event store declares on its `capabilities` property.

::: protean.port.event_store.EventStoreCapabilities
    options:
      show_root_heading: false

---

## RawMessage

The row an event store returns from a read.

::: protean.port.event_store.RawMessage
    options:
      show_root_heading: false

---

## EventStoreHealth

What `health()` reports: whether the store answered, and its connection pool
counts when the store has a pool.

::: protean.port.event_store.EventStoreHealth
    options:
      show_root_heading: false

---

## EventStore

The service that `domain.event_store` returns. It holds the domain's adapter
and provides reads, writes, aggregate loading, snapshots, causation tracing and
the integrity check.

::: protean.infra.event_store.EventStore
    options:
      show_root_heading: false

---

## CausationNode

Tree node that `build_causation_tree()` returns. Each node is one message
from the group that shares a `correlation_id`.

| Attribute | Type | Description |
|-----------|------|-------------|
| `message_id` | `str` | The message's `headers.id` |
| `message_type` | `str` | The message's type string, such as `Shipping.OrderPlaced.v1` |
| `kind` | `str` | `"EVENT"` or `"COMMAND"` |
| `stream` | `str` | The stream name |
| `time` | <code>str &#124; None</code> | Write timestamp from `isoformat()`, or from `str()` when the stored value has no `isoformat()` |
| `global_position` | <code>int &#124; None</code> | Global position in the event store |
| `children` | `list[CausationNode]` | Messages caused by this message, in `global_position` order |
| `handler` | <code>str &#124; None</code> | Handler that processed the message |
| `duration_ms` | <code>float &#124; None</code> | How long the handler took, in milliseconds |
| `delta_ms` | <code>float &#124; None</code> | Time since the parent message, in milliseconds |

`build_causation_tree()` leaves `handler`, `duration_ms` and `delta_ms` as
`None`. The Observatory fills them in.

::: protean.infra.causation.CausationNode
    options:
      show_root_heading: false

---

## verify

The integrity check that `domain.event_store.verify()` runs. Pass it an
adapter to check one that is not the domain's.

::: protean.infra.integrity.verify
    options:
      show_root_heading: false

---

## IntegrityReport

The result of `verify()`, and the `data` payload of
`protean eventstore verify --json`.

::: protean.infra.integrity.IntegrityReport
    options:
      show_root_heading: false

---

## IntegrityViolation

One broken invariant that `verify()` found.

::: protean.infra.integrity.IntegrityViolation
    options:
      show_root_heading: false

---

## ViolationKind

The kinds of `IntegrityViolation`. Each value is the string that
`--json` writes.

::: protean.infra.integrity.ViolationKind
    options:
      show_root_heading: false
