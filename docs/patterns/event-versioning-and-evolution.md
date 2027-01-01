# Event versioning and evolution

## The problem

Six months after launch, the business asks for a change: orders should now
track a `discount_code` field. The developer adds the field to the `Order`
aggregate and to the `OrderPlaced` event:

```python
--8<-- "patterns/event-versioning-and-evolution/001/domain.py:problem"
```

The change works for new orders. But in an event-sourced system, the event
store contains thousands of old `OrderPlaced` events that were written
*without* `discount_code`. When the system replays these events to rebuild
an aggregate, the old events don't match the new class definition. If
`discount_code` had no default, every historical event would fail validation.

Even in non-event-sourced systems, event handlers and projectors process
events from a stream. When a consumer catches up on historical events after
a deployment, it encounters old events with the old schema. If the consumer
expects the new field, it breaks.

The fundamental tension: **events are immutable facts stored forever, but the
domain model evolves continuously**.

This tension produces specific failure modes:

- **Deserialization failures**: Old events lack new required fields. The
  deserializer raises an error, halting event replay or subscription processing.

- **Consumer breakage**: A projector expects `event.discount_code` but
  encounters an old event without it. The projector crashes or produces
  incorrect projections.

- **Silent data corruption**: An old event has a field with different semantics
  than the current definition. The consumer processes it with current-version
  logic, producing subtly wrong results.

- **Deployment coupling**: If all consumers must be updated simultaneously when
  an event schema changes, you lose the ability to deploy services independently.

---

## The pattern

Evolve event schemas **backward-compatibly** by default. When backward
compatibility is impossible, use explicit versioning and transformation
strategies to bridge old and new schemas.

The golden rules:

1. **New fields get defaults where possible**: A default keeps old payloads
   readable. When no sensible default exists, use an upcaster or a new event
   type (rule 4).
2. **Old fields stay by default**: Keep and deprecate an unused field so old
   payloads stay deserializable. To remove one, enable lenient mode, which
   drops the field on read and discards its data
   (see [ADR-0040](../adr/0040-schema-evolution-ladder.md)).
3. **Semantics never change**: A field's meaning is permanent. If the meaning
   changes, create a new field or a new event type.
4. **Structural changes are versioned**: When weak schema cannot express a
   change (a type change, a newly required field), you bump the version and add
   an upcaster. When no transformation can convert the old payload, you retire
   the old event type and create a new one.

---

## Backward-compatible changes

These changes keep old events readable without an upcaster. One exception
applies to events: an added field that does not sort last, or a rename that
moves a field to a different place in the sorted order, moves Protobuf field
numbers, and that needs a version bump (see below).

### Adding optional fields with defaults

The most common evolution. Add a new field with a default value that preserves
the behavior of events written before the field existed:

```python
--8<-- "patterns/event-versioning-and-evolution/002/domain.py:before"
```

```python
--8<-- "patterns/event-versioning-and-evolution/003/domain.py:after"
```

Old events deserialize successfully: `discount_code` is `None`, `channel` is
`"web"`. Consumers that don't know about the new fields ignore them. Consumers
that do know about them treat `None` / `"web"` as the legacy case.

A new field that moves a Protobuf field number, as `channel` and
`discount_code` do here, also needs a version bump and an upcaster. See the
[`field_number_changed` rule](../reference/compatibility/index.md#breaking-change-rules).

**Rules for adding fields:**

- Give every new field on an existing event type a default
- Choose defaults that preserve pre-change behavior
- Document when the field was added (useful for consumers that reason about
  event history)

### Adding new event types

When a new business operation is introduced, create a new event type:

```python
--8<-- "patterns/event-versioning-and-evolution/003/domain.py:new_type"
```

Existing consumers keep working when you add a new event type. Consumers that
don't handle `OrderGiftWrapped` ignore it.

### Widening field types

Changing a field's type to accept a broader range of values is safe if the
serialization format is compatible:

```python
# fragment
# Before: status with limited choices
status: str = field(choices=["pending", "shipped"])

# After: status with more choices
status: str = field(choices=["pending", "shipped", "returned", "refunded"])
```

Old events still match. New events use the expanded set of choices. Consumers
should already process unknown values without failing.

### Renaming a field

Renaming a field is normally a breaking change: the old key disappears and a
new one takes its place, so stored payloads no longer match. Declare the old
name with `renamed_from` to make the rename backward-compatible instead:

```python
--8<-- "patterns/event-versioning-and-evolution/004/domain.py:before"
```

```python
--8<-- "patterns/event-versioning-and-evolution/005/domain.py:after"
```

A stored payload written with the old `name` key now deserializes into
`customer_name` without an upcaster. `renamed_from` also accepts a list of
aliases (`renamed_from=["name", "full_name"]`) when a field has been renamed
more than once. The compatibility checker reads the declared rename and reports
a safe `field_renamed` change rather than a breaking remove + add, with the
exceptions below. Keep the `renamed_from` declaration for as long as payloads
written under the old name may still be read.

A rename only stays safe when the field type is unchanged: renaming *and*
changing the type (say `str` to `int`) is still breaking, because an
old payload's value cannot satisfy the new type. The checker reports that as a
`field_type_changed` change. Write an upcaster to convert the old value to the
new type. A `Decimal` field renamed with a lower or newly added `precision`, or
a different `scale`, is breaking the same way. So is a `list`, `set` or `dict`
field renamed with a value type that was added, changed or removed. For a
union, the checker compares the type names that the IR records, so adding or
removing a type counts as a change when it adds or removes one of those names.

When the renamed field keeps its type and gets a stricter check, such as a lower
`max_length`, the checker reports a breaking `field_check_tightened`. An added or
changed validator gives a breaking `field_validator_changed`. Write an upcaster
that turns each old value into one the new check accepts.

A stored `None` no longer loads when a renamed field stops accepting `None`.
Write an upcaster that gives an empty field a value. What the checker reports
depends on what else the rename changes:

- **Type, value type and `Decimal` shape stay the same:** a breaking
  `field_made_non_nullable`. A `str | None` field that becomes `str` also gains a
  `min_length` of 1 when neither version declares a `min_length`. The checker
  reports that as a breaking `field_check_tightened`.
- **A `Decimal` field's `precision` is raised and its `scale` stays the same:**
  only the safe `field_renamed` and `field_precision_widened`. The checker does not
  report the lost `None`.
- **The type or value type changes, or the `Decimal` shape changes in a breaking
  way:** the `field_type_changed` described above, and no entry for the lost
  `None`.

A rename on an event that moves a Protobuf field number needs a version bump
too. See the
[`field_number_changed` rule](../reference/compatibility/index.md#breaking-change-rules).

---

## Strategies for breaking changes

When backward-compatible evolution isn't possible, use one of these strategies:

### Strategy 1: New event type

The cleanest approach for significant schema changes. Create a new event type
and keep the old one for historical events:

```python
--8<-- "patterns/event-versioning-and-evolution/006/domain.py:event_types"
```

The aggregate now raises `OrderPlacedV2`. Consumers must handle both types:

```python
# fragment
--8<-- "patterns/event-versioning-and-evolution/006/domain.py:handler"
```

**When to use:** Significant structural changes, changed semantics, new required
fields whose value cannot be computed from historical data, or a rename bundled
with one of those. A pure rename uses `renamed_from` and needs no new event type.
When you can compute a required field's value from the old payload, use an
upcaster (Rung 2 of the schema-evolution ladder).

#### Marking the old event deprecated

Once the aggregate raises the new event, mark the old one deprecated and point
`superseded_by` at its replacement:

```python
# fragment
--8<-- "patterns/event-versioning-and-evolution/007/domain.py:domain"
--8<-- "patterns/event-versioning-and-evolution/007/domain.py:deprecated"
```

The old class stays registered so historical events keep deserializing, while a
deprecation warning and a `protean check` diagnostic flag its continued use. See
the [deprecation lifecycle](../reference/compatibility/index.md#deprecation-lifecycle).

### Strategy 2: Upcasting on read

Transform old events to the new schema when they're read from the event store,
before they reach the handler. This keeps handlers simple. They only see the
latest schema.

Protean provides built-in upcasting via the `Upcaster` base. Each
upcaster transforms raw event data from one version to the next. The framework
chains upcasters automatically so that a v1 event passes through v1→v2 and
v2→v3 before reaching handlers.

```python
--8<-- "patterns/event-versioning-and-evolution/008/domain.py:import"
--8<-- "patterns/event-versioning-and-evolution/008/domain.py:upcasters"
```

Upcasting happens transparently during deserialization, between reading the raw
message from the event store and constructing the typed event object. All
handlers (`@apply`, `@handle`, projectors) always receive the current schema, regardless
of which version was originally stored.

**When to use:** Type changes, field splits or merges, or calculated new fields
where a reasonable transformation exists. Useful when you don't want handlers to
know about historical schemas. A pure rename uses `renamed_from` and needs no
upcaster, unless it moves a Protobuf field number.

**Trade-off:** Upcasting adds a processing layer and must be maintained as
schemas evolve further. Each version needs an upcaster to the next.

See the [Event Upcasting guide](../guides/consume-state/event-upcasting.md) for a complete
walkthrough with real-world examples.

### Strategy 3: Tolerant reader

Design consumers to be tolerant of fields an event may not carry:

```python
--8<-- "patterns/event-versioning-and-evolution/009/domain.py:handler"
```

The consumer reads whatever fields are present and provides sensible defaults
for missing ones. This is pragmatic but can lead to scattered
default-handling logic.

**When to use:** Consumers that don't require strict schemas (analytics,
logging, monitoring). Not suitable for consumers that need precise data
(financial calculations, projections).

### Lenient deserialization (read-path escape hatch)

To read old payloads that still carry fields the event no longer declares, opt
into lenient deserialization for the domain or for one event. See
[Read legacy payloads leniently](../guides/evolving-events.md#read-legacy-payloads-leniently).

---

## Fact events and schema evolution

Protean's `fact_events=True` auto-generates events from the aggregate's
current schema. When the aggregate changes, fact events automatically reflect
the new schema.

This simplifies some evolution scenarios but creates others:

```python
--8<-- "patterns/event-versioning-and-evolution/010/domain.py:fact_events"
```

**Benefits:**

- Each fact event matches the aggregate's schema at the time Protean raises it
- No manual event class maintenance
- Projections that mirror the aggregate get updates automatically

**Risks:**

- Historical fact events in the store have the old schema (no `currency`)
- Consumers that process historical fact events must handle missing fields
- Adding a new required field to the aggregate changes the fact event schema

**Mitigation:**

- Treat fact events as eventually-consistent snapshots, not as precise
  historical records
- Use delta events for precise historical semantics
- When you use fact events, give every new aggregate field a default

---

## Naming conventions for versioned events

When creating new event versions, use clear naming:

| Approach | Example | When to Use |
|----------|---------|-------------|
| Suffix version | `OrderPlacedV2` | Clear versioning, easy to search |
| Descriptive name | `OrderPlacedWithCurrency` | When the change has business meaning |

The suffix approach (`V2`, `V3`) is the most common because it's simple and
unambiguous. Avoid descriptive names for minor changes. They become unwieldy
(`OrderPlacedWithCurrencyAndDiscount`).

A suffixed name such as `OrderPlacedV2` makes a new event type, a class that
sits beside `OrderPlaced`. A new version of one event keeps its class name,
raises `__version__`, and adds an upcaster from each older version. Two classes
with one name would share one base type, `Domain.ClassName`, because the type
string holds the class name and the version and leaves out the module. `domain.init()` raises
`ConfigurationError` when two events or commands in a domain share a class
name, at any versions.

---

## Event store considerations

### Never modify stored events

Events in the store are immutable historical records. Never update, delete, or
"fix" stored events. If an event was written incorrectly, handle it through
upcasting or compensating events. Rewriting a whole stream during a deliberate
operator migration (see [Migration Strategies](#migration-strategies)) is the one
exception to this rule; a single stored event is never edited in place.

```python
--8<-- "patterns/event-versioning-and-evolution/011/domain.py:correcting_event"
```

### Stream position after schema changes

When you deploy a schema change, existing events in the stream remain
unchanged. New events use the new schema. The stream contains a mix of old
and new schemas. Consumers must handle both. A mixed stream is the normal
result of a deployment. A deliberate operator migration (see
[Migration Strategies](#migration-strategies)) is the one thing that rewrites
existing events.

### Snapshots and schema changes

Snapshots do not go through upcasters. See [Snapshots and schema
changes](../guides/change-state/snapshots.md#snapshots-and-schema-changes).

### Replaying from the beginning

If you replay an event-sourced aggregate from the beginning of its stream,
it will encounter every historical event version.

**With upcasting (recommended):** Register upcasters and keep a single
`@apply` handler per event type. The framework transforms old events before
they reach the handler:

```python
--8<-- "patterns/event-versioning-and-evolution/012/domain.py:aggregate"
```

**Without upcasting:** The `@apply` handlers must handle all versions
manually, either with separate handlers for each version or tolerant-reader
patterns:

```python
--8<-- "patterns/event-versioning-and-evolution/013/domain.py:events"
--8<-- "patterns/event-versioning-and-evolution/013/domain.py:aggregate"
```

---

## Migration strategies

An upcaster chain can grow long enough that maintaining it costs more than it
saves. At that point, rewrite the stored events once, so no upcaster runs on
every read. A one-time rewrite is the top rung of the
[schema-evolution ladder](../adr/0040-schema-evolution-ladder.md), the ordered
list of evolution strategies. The copy-transform pattern and in-place
transformation both rewrite the contents of an event store. That is migration
work, so Protean leaves both to operators and does not build them into core.

### The copy-transform pattern

For large schema changes, create a new stream with transformed events:

1. Read events from the old stream
2. Transform each event to the new schema
3. Write to a new stream
4. Switch consumers to the new stream
5. Keep the old stream for audit purposes

Copy-transform copies and transforms every event in the stream, so it is
costly, but the new stream holds no events in historical schemas.

### In-place transformation

In-place transformation rewrites the events in the existing stream to the
current schema. It also retags them with the current type and version, so a
rewritten event no longer goes through upcasting on read. It keeps the stream
name and skips the consumer cutover that copy-transform needs. But it loses the
original payloads unless you archive them first. When the old schema has no
audit value and the stream name must stay stable, use in-place transformation.

### The dual-write transition

During a migration period, produce both old and new event types:

```python
# fragment
def place(self):
    # Raise both old and new events during transition.
    # For ES aggregates, each raise_() invokes its @apply handler —
    # ensure only one handler performs the actual state mutation.
    self.raise_(OrderPlaced(
        order_id=self.order_id,
        customer_id=self.customer_id,
        items=[item.to_dict() for item in self.items],
        total=self.total,
    ))

    self.raise_(OrderPlacedV2(
        order_id=self.order_id,
        customer_id=self.customer_id,
        line_items=[item.to_dict() for item in self.items],
        subtotal=self.total - self.tax,
        tax=self.tax,
        total=self.total,
        currency=self.currency,
    ))

@apply
def on_order_placed(self, event: OrderPlaced):
    """V1 handler — performs the actual state mutation."""
    self.status = "placed"
    self.customer_id = event.customer_id
    self.total = event.total

@apply
def on_order_placed_v2(self, event: OrderPlacedV2):
    """V2 handler — no-op during dual-write, since V1 already set state."""
    pass
```

Consumers migrate from `OrderPlaced` to `OrderPlacedV2` at their own pace.
Once all consumers have migrated, stop raising the old event and move the
state mutation logic into `on_order_placed_v2`.

**Trade-off:** The aggregate raises two events for every operation during
the transition period. Events in the store contain duplicated information.
Keep the transition period short.

---

## Anti-patterns

### Changing field semantics

```python
# fragment
# Version 1: total includes tax
class OrderPlaced(Event):
    total: float  # Includes tax

# Version 2: total excludes tax (BREAKING CHANGE)
class OrderPlaced(Event):
    total: float  # Now excludes tax
```

The field name is the same, but the meaning changed. Every consumer that
processes historical events will compute wrong values. Create a new field
instead: `subtotal` for the tax-exclusive amount.

### Removing fields

```python
# fragment
# Version 1
class OrderPlaced(Event):
    customer_name: str

# Version 2: removed customer_name (BREAKING CHANGE)
class OrderPlaced(Event):
    pass  # customer_name removed
```

Consumers that expect `customer_name` will crash. Even if no current consumer
needs it, historical events in the store still carry the field. Keep the field
and mark it with `deprecated=`. To remove it under lenient mode, see rule 2 in
[The Pattern](#the-pattern).

### Required fields on existing events

```python
# fragment
# NEVER add a required field to an existing event
class OrderPlaced(Event):
    order_id: str
    currency: str  # BREAKS all historical events
```

Historical events don't have `currency`, so deserialization fails. Give a new
field a default, or supply the value with an upcaster when it can be computed, or
create a new event type. The Decision Guide below lists the routes.

---

## Decision guide

This diagram shows the schema-evolution ladder:

--8<-- "diagrams/schema-evolution-ladder.md"

| Change Type | Safe? | Strategy |
|-------------|-------|----------|
| Add optional field with default | Yes | add it (bump the version and add an upcaster if the new field moves a Protobuf field number) |
| Add new event type | Yes | Add handler methods |
| Add more choices to a field | Yes | Consumers handle unknowns |
| Rename a field | Yes | `renamed_from` (same type, still accepts `None` if it did before, no version bump unless the rename moves a Protobuf field number) |
| Retire an event | Yes | `deprecated=` and `superseded_by=` |
| Remove a field | With lenient mode | Deprecate, or read old payloads leniently (drops its data) |
| Change field type | No | Version bump + upcaster, or a new field / event type |
| Change data structure, such as flat to nested | No | Version bump + upcaster |
| Change field semantics | No | New field name or new event type |
| Record a different business operation, or an event of another aggregate | No | New event type |
| Add required field without default | No | Give it a default, an upcaster to supply a computable value, or a new event type |
| Split event into multiple events | No | New event types + transition period |

---

## Summary

| Aspect | Approach |
|--------|----------|
| Adding data | Optional fields with defaults |
| New operations | New event types |
| Renamed fields | `renamed_from` (weak schema) |
| Changed semantics | New field name or new event type |
| Consumer compatibility | Tolerant reader pattern |
| Historical replay | Upcasters normalize old events so @apply handlers see the current schema; without upcasters, handle each version in the handler |
| Large migrations | In-place transformation, copy-transform, or dual-write transition |
| Stored events | Appended to in normal operation; rewritten only by an operator migration |

Events are permanent contracts. Evolve them the way you evolve APIs. Adding an
optional field is safe, unless it moves a Protobuf field number, which needs a
version bump. Structural changes are versioned or replaced. New fields get defaults. Old fields stay unless you opt into lenient reads, which drop them.
Semantics never change. When in doubt, create a new event type.

---

!!! tip "Related reading"
    **Concepts:**

    - [Events](../concepts/building-blocks/events.md): Event fundamentals, versioning, and immutability.

    **Guides:**

    - [Evolving Events Over Time](../guides/evolving-events.md): The how-to guide for this page, which follows one running example through the end-to-end evolution workflow.
    - [Event Upcasting](../guides/consume-state/event-upcasting.md): The upcaster mechanism in depth.
    - [Events](../guides/domain-definition/events.md): Defining and versioning events.

    **Tooling:**

    - [`protean events catalog`](../reference/cli/data/events.md): List every event with its version, deprecation/supersession, and upcaster chain.
    - [`protean schema generate --format`](../reference/cli/schema.md): Emit JSON Schema, Avro, or Protobuf contracts.
    - [`protean ir diff`](../reference/cli/ir.md): Avro-style `BACKWARD`/`FORWARD`/`FULL`/`NONE` compatibility verdict for a change.
