# Chapter 11: Upcasting Events When Requirements Change

Six months after launch, new anti-money-laundering regulations require
that every deposit record its **source type**, whether the funds came from
cash, wire transfer, ACH, or check. The `DepositMade` event needs a new `source_type` field.

But the event store contains hundreds of thousands of historical
`DepositMade` events that lack this field. Rewriting history is not an
option, that defeats the purpose of Event Sourcing.

The answer is **upcasting**: transparently transforming old event payloads into
the current schema during deserialization. The old events are never rewritten.
Protean upgrades the old events each time it reads them.

## Versioning the Event

First, bump the event to v2 and add the new field:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch11/domain.py:deposit_made_v2"
```

The `__version__ = 2` attribute tells Protean this is the current
schema. Historical events stored as `"v1"` will need transformation.

## Writing the Upcaster

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch11/domain.py:upcaster"
```

The upcaster is a simple class:

- **`event_type=DepositMade`**: Which event this upcaster handles.
- **`from_version=1`, `to_version=2`**: The version transition.
- **`upcast(self, data: dict) -> dict`**: Transforms the old payload.
  Here, we add `source_type = "unknown"` since we cannot determine the
  source for historical deposits.

## How It Works

When the event store reads a message with type
`Fidelis.DepositMade.v1`:

1. Protean looks up the upcaster chain for `DepositMade`
2. Finds `v1 → v2` upcaster
3. Calls `upcast()` to transform the data
4. Instantiates the current `DepositMade` (v2) class with the
   transformed data

The historical event in the store is untouched. The transformation
happens at read time, lazily.

## Chaining Upcasters

Later, regulations add a `currency` field. Bump to v3:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch11_v3/domain.py:deposit_made_v3"
--8<-- "guides/getting-started/es-tutorial/ch11_v3/domain.py:upcaster_v2_to_v3"
```

Protean automatically chains: **v1 → v2 → v3**. A historical v1 event
passes through both upcasters before reaching the handler.

## Startup Validation

During `domain.init()`, Protean validates upcaster chains:

- **No duplicate registrations**: Two upcasters for the same
  `from_version → to_version` transition
- **No cycles**: V1 → v2 → v1 would loop forever
- **Convergent chains**: All paths must reach the same terminal version
  (the current `__version__`)

If any validation fails, `domain.init()` raises an error immediately.

A chain that reaches the current version but leaves out an older one passes
`domain.init()`. If `DepositMade` at version 3 had only a v1 → v3 upcaster, the
domain would start and a stored v2 event would fail to load. `protean check`
reports the uncovered version as an `UPCASTER_GAP` warning. See [Version
gaps](../../consume-state/event-upcasting.md#version-gaps-protean-check).

## Performance

- **Current events (v2 reading v2)**: Zero overhead. Direct type lookup,
  no upcasting.
- **Old events (v1 reading v2)**: O(N) where N is the number of version
  hops. For v1 → v3 with two upcasters, N = 2. Two upcaster calls per event add
  a negligible cost.
- **Never rewrite events**: The event store is append-only in normal operation,
  and upcasting respects that by transforming old payloads in memory. A deliberate
  operator migration is the separate exception; see [Migration
  Strategies](../../../patterns/event-versioning-and-evolution.md#migration-strategies).

## What We Built

- **Event versioning** with `__version__ = 2` on the event class.
- An **upcaster** declared as a subclass of `Upcaster` that transforms old payloads.
- **Upcaster chains** that automatically compose (v1 → v2 → v3).
- **Startup validation** that catches broken chains at init time.
- **Lazy migration**: Events are never rewritten, only transformed at
  read time.

For a schema change like this one, upcasting takes the place of rewriting
the stored events. The events stay as they were written, and the system keeps
running. When an upcaster chain grows long enough that keeping it costs more
than it saves, rewriting the stored events becomes the better choice.
[ADR-0040](../../../adr/0040-schema-evolution-ladder.md) describes each
option and when it applies.

## Full Source

??? example "fidelis.py after chapter 11"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch11/domain.py:full"
    ```

## Next

[Chapter 12: Snapshots for High-Volume Accounts →](12-snapshots.md)
