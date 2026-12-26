# Snapshots

<span class="pathway-tag pathway-tag-es">ES</span>

As event-sourced aggregates accumulate events, loading them requires
replaying every event from the beginning. Snapshots periodically
store the aggregate's full state, so loading only needs to replay
events since the last snapshot.

---

## How snapshots work

1. When loading an aggregate, Protean checks for a snapshot in the
   snapshot stream (`{category}:snapshot-{id}`)
2. If a snapshot exists, the aggregate is initialized from the snapshot
   and only post-snapshot events are replayed
3. After replaying the events, the load writes a fresh snapshot if enough new
   events exist, as the [snapshot threshold](#configuration) sets

Snapshots are an optimization. They are never the source of truth. The event
stream is authoritative. You can delete all snapshots and rebuild them at any
time, unless
[`protean eventstore prune`](../../reference/cli/data/eventstore.md#protean-eventstore-prune)
has deleted the events a snapshot covers. On a pruned stream the snapshot holds
the only record of those events. Without it, a load raises
`ObjectNotFoundError` and `protean snapshot create` cannot rebuild it.

---

## Snapshots and schema changes

When you change an event-sourced aggregate's fields, a snapshot written before
the change may no longer match the class. When you rename a field, remove one,
or add a required one, the stored snapshot no longer matches the current
schema. Protean can then no longer construct the aggregate from that snapshot.
A snapshot whose values break a field check or a `post` invariant is discarded
in the same way, and so is a snapshot with no `_version`.

Protean handles this on load. It reads the snapshot first. When the snapshot no
longer constructs the aggregate, Protean discards the snapshot and rebuilds the
aggregate from the event stream, the authoritative record. On a pruned stream
the early events are gone, so the load raises `ObjectNotFoundError` instead.
Once the replayed
event count reaches the threshold, a fresh snapshot in the current schema
replaces the stale one, so later loads are fast again.

In two cases, Protean discards and logs a stale snapshot again on each load
without writing a fresh one. The first is an `at_version` query whose requested
version is at or above the snapshot version. The second is an aggregate holding
fewer events than the threshold. Rebuild with `protean snapshot create` or
`domain.create_snapshots(YourAggregate)` to stop the repeat. On a stream that
holds every position from 0, an `as_of` query never reads snapshots, so it neither
uses nor discards them.

Each discard is logged as a WARNING on the
[`protean.snapshot`](../../reference/logging.md#proteansnapshot) channel, with
the aggregate name, its identifier, and the reason the snapshot was rejected.

---

## `Reference` links in a snapshot

A snapshot leaves out the link of a `Reference` field. An aggregate loaded from a
snapshot holds `None` in an optional link, unless an event after the snapshot sets
it. The load logs no warning. To keep the identifier of another aggregate in
every load, declare the field as `Identifier()`.

---

## Configuration

Set the snapshot threshold globally in `domain.toml`:

```toml
snapshot_threshold = 50
```

A load of the latest version counts the events since the last snapshot, or all
events when no usable snapshot exists. It writes a new snapshot when the count
meets or exceeds this value. A load that starts from a snapshot also needs at
least two new events, so after the first snapshot a threshold of 1 acts as 2.
The configuration reference states the
[default](../../reference/configuration/index.md#snapshot_threshold).

---

## Manual snapshot creation

The examples below use this event-sourced `Account`, with one account
`acc-001` that has three events:

```python
--8<-- "guides/change-state/snapshots/001/domain.py:aggregate"
```

### Programmatic API

```python
--8<-- "guides/change-state/snapshots/001/domain.py:manual"
```

### CLI

```bash
# Single aggregate instance
protean snapshot create --domain=myapp --aggregate=Account --identifier=acc-001

# All instances of one aggregate
protean snapshot create --domain=myapp --aggregate=Account

# All event-sourced aggregates in the domain
protean snapshot create --domain=myapp
```

---

## Interaction with temporal queries

A temporal query creates no snapshot. See
[how `at_version` and `as_of` use snapshots](./temporal-queries.md#interaction-with-snapshots).

---

## When to snapshot

Once a snapshot that fits the current class exists, a load of the latest version
replays only the events after it, whatever the length of the stream. The
threshold does not cap a load: when one save appends 100 events, the next load
replays all 100.

| Threshold | Loads | Snapshot writes | Choose it when |
|-----------|-------|-----------------|----------------|
| Lower | Replay fewer events | More frequent | You load the aggregate often, or its `@apply` methods are slow |
| Higher | Replay more events | Less frequent | The aggregate's serialized state is large |

To write snapshots outside a load, schedule the CLI command as a cron job:

```bash
# Nightly snapshot refresh
0 2 * * * protean snapshot create --domain=myapp
```

---

!!! seealso "See also"
    - [Snapshot CLI Reference](../../reference/cli/data/snapshot.md):
      Full CLI command documentation.
    - [Event Store Setup](./event-store-setup.md):
      Configuring the event store provider.
    - [Temporal Queries](./temporal-queries.md):
      Time-travel queries for event-sourced aggregates.
