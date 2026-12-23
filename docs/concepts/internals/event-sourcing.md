# Event Sourcing Internals

An event-sourced aggregate keeps no stored state of its own. It records what
happened, and derives its state by replaying those events. Three mechanisms
make that work: `raise_()` triggers the `@apply` handlers, reconstruction
replays a stream to rebuild an instance, and version tracking keeps the
aggregate and its stream in step.

## The Single Source of Truth

The central design principle: **`@apply` handlers are the only place where
event-sourced aggregate state is mutated.** Both the live path (processing
commands) and the replay path (loading from event store) call the same `@apply`
handlers, which removes an entire class of bugs where live behavior diverges
from replay behavior.

```
Live path:    business_method() → raise_() → @apply handler → state mutated
Replay path:  from_events()    → _apply()  → @apply handler → state mutated
```

## `raise_()` for Event-Sourced Aggregates

When `raise_()` is called on an event-sourced aggregate, it performs these
steps in order:

1. **Validate** the event is associated with this aggregate
2. **Increment** `_version` (for non-fact events)
3. **Build metadata**: Identity, stream name, sequence ID, headers, checksum
4. **Append** the enriched event to `_events`
5. **Invoke `@apply` handler**: Wrapped in `atomic_change()` so invariants
   are checked before and after the handler runs

Step 5 is the key difference from non-ES aggregates, where `raise_()` only
collects events without calling handlers.

If any of steps 2 to 5 raises, `raise_()` sets `_version` and
`_event_position` back to their values from before the call, removes the
event from `_events`, and re-raises the error. That covers a failing event
enricher as well as the `@apply` handler and the invariant checks around it.
Events the handler raised itself are removed too. Field changes the handler
made stay in place.

```python
# fragment
# Inside raise_():
mark = self._event_mark()
try:
    # Steps 2 to 5. For ES aggregates and non-fact events, this ends with:
    #     with atomic_change(self):
    #         self._apply_handler(event_with_metadata)
    self._record_event(event, stream)
except BaseException:
    self._rewind_events(mark)
    raise


def _event_mark(self):
    return len(self._events), self._version, self._event_position


def _rewind_events(self, mark):
    events_count, self._version, self._event_position = mark
    del self._events[events_count:]
```

Fact events are excluded because they are auto-generated snapshots that don't
carry domain semantics. They don't have `@apply` handlers.

## `_apply_handler()` vs `_apply()`

These two methods serve different roles:

### `_apply_handler(event)`

Invokes the registered `@apply` handler(s) for an event **without**
touching `_version`. This is the shared core used by both paths:

- Called by `raise_()` during live operations (version already incremented
  by `raise_()` before the handler runs)
- Called by `_apply()` during replay (version incremented by `_apply()`
  after the handler runs)

Raises `IncorrectUsageError` (`No @apply handler registered for event ...`)
if no handler is registered.

### `_apply(event)`

The replay-specific method. Sets `_replaying` for the duration of the handler,
calls `_apply_handler()`, restores the previous `_replaying` value in a
`finally` block, then
increments `_version`. Used exclusively during aggregate reconstitution from
events:

```python
# fragment
def _apply(self, event):
    previous = self._replaying
    self._replaying = True
    try:
        self._apply_handler(event)
    finally:
        self._replaying = previous
    self._version += 1
```

`_replaying` is the replay-only signal that lets an assignment to a
[`reserved`](../../reference/domain-elements/element-bases.md) (removed)
field name drop instead of raising. `Aggregate.__getattr__` reads the same
flag: while it is set, a call to the `add_<name>` or `remove_<name>` helper of
a reserved association does nothing, so the child entities that the call would
have added are not rebuilt. `get_one_from_<name>` and `filter_<name>` still
raise. The live `raise_()` path calls `_apply_handler()` directly and never
sets the flag, so a live write or helper call on a removed field still raises.

## Aggregate Construction

### `_create_for_reconstitution()`

Creates a blank aggregate instance for event replay, **bypassing all
Pydantic validation**. Uses `__new__` to skip `__init__` entirely:

1. Creates instance via `cls.__new__(cls)`
2. Initializes Pydantic internals (`__dict__`, `__pydantic_extra__`, etc.)
3. Sets private attributes with defaults (`_version=-1`, `_events=[]`, etc.)
4. **Suppresses invariant checks** (`_disable_invariant_checks=True`).
   Intermediate states during replay may violate invariants that will be
   satisfied once all events are applied
5. Initializes all model fields to `None`
6. Initializes each Reference's link value to `None`
7. Sets up HasMany pseudo-methods (`add_*`, `remove_*`, etc.)
8. Discovers invariants from the MRO

`_create_for_reconstitution()` follows the same pattern as the
`Entity.__deepcopy__` method.

### `_create_new(**identity_kwargs)`

Used by factory methods to create a new ES aggregate with identity:

1. Calls `_create_for_reconstitution()` to get a blank aggregate
2. **Enables invariant checks** (`_disable_invariant_checks=False`)
3. Sets identity, from `identity_kwargs` if provided, otherwise auto-generates via `_generate_identity()`

All state beyond identity is populated by the creation event's `@apply`
handler when the factory calls `raise_()`:

```python
--8<-- "concepts/internals/event-sourcing/001/domain.py:place"
```

### `from_events(events)`

Reconstructs an aggregate from a list of stored events:

1. Raises `IncorrectUsageError` if the list is empty
2. Calls `_create_for_reconstitution()` to get a blank aggregate
3. Applies each event via `_apply()` (handler + version increment)
4. Enables invariant checks after all events are applied

```python
# fragment
@classmethod
def from_events(cls, events):
    if not events:
        raise IncorrectUsageError(
            f"Cannot reconstitute `{cls.__name__}` from an empty event list"
        )

    aggregate = cls._create_for_reconstitution()
    for event in events:
        aggregate._apply(event)
    aggregate._disable_invariant_checks = False
    return aggregate
```

The first event's `@apply` handler must set **all** fields including identity.
There is no special treatment of the first event.

## Version Tracking

Version management is split between the live path and replay path to
avoid double-incrementing:

| Path | Who increments `_version` | When |
|------|---------------------------|------|
| Live (`raise_()`) | `raise_()` itself | Before calling `_apply_handler()` |
| Replay (`_apply()`) | `_apply()` | After calling `_apply_handler()` |

With this split, Protean increments the version exactly once for each event, on
either path.

## Invariant Checking

During live operations, `raise_()` wraps the `@apply` call in
`atomic_change()`. This context manager:

1. Runs `_precheck()` before the handler (pre-invariants)
2. Suppresses per-field invariant checks during the handler
3. Runs `_postcheck()` after the handler (post-invariants)

During replay, invariant checks are disabled entirely
(`_disable_invariant_checks=True`) because intermediate states may
violate invariants that are only satisfied after all events are applied.
Checks are re-enabled when `from_events()` completes.

## Association Handling for ES Aggregates

Event-sourced aggregates don't have traditional database tables for child
entities. When an association field's cache misses during a `__get__` call
on an ES aggregate, the framework skips the database query. An empty
`HasMany` reads as an empty list, and an empty `HasOne` reads as `None`:

```python
# fragment
# In Association.__get__:
root = getattr(instance, "_root", None) or instance
if getattr(getattr(root, "meta_", None), "is_event_sourced", False):
    reference_obj = [] if isinstance(self, HasMany) else None
    self.set_cached_value(instance, reference_obj)
```

State for associated entities in ES aggregates is managed entirely through
events and `@apply` handlers using the `add_*` pseudo-methods.

## Event Upcasting

When the event store contains events from older schema versions, the upcasting
system transparently transforms them to the current schema before they reach
`@apply` handlers. This happens during `Message.to_domain_object()`, which is
called by `load_aggregate()` for every event in the stream.

See [Event Upcasting Internals](./event-upcasting.md) for the full
architecture, chain building algorithm, and integration details.

## Snapshots

### Automatic Snapshots

During `load_aggregate()`, Protean checks whether the number of events since
the last snapshot (or total events if no snapshot exists) reaches the
`snapshot_threshold` configuration (default: 10). If so, a new snapshot is
written to the snapshot stream (`{category}:snapshot-{identifier}`).

Snapshots contain the aggregate's full state via `to_dict()` and are stored
with type `"SNAPSHOT"`. When loading an aggregate, the event store first
checks for a snapshot, initializes the aggregate from it, then replays only
events that occurred after the snapshot.

### Manual Snapshots

Manual snapshot creation bypasses the threshold and produces a fresh snapshot
by replaying the entire event stream. On a stream that
[`protean eventstore prune`](../../reference/cli/data/eventstore.md#protean-eventstore-prune)
has trimmed, it keeps the existing snapshot. `create_snapshot` raises
`ObjectNotFoundError` for such a stream. `create_snapshots` and
`create_all_snapshots` log a warning, skip the stream and leave it out of the
count:

??? example "The domain this example uses"

    ```python
    --8<-- "concepts/internals/event-sourcing/002/domain.py:domain"
    ```

```python
--8<-- "concepts/internals/event-sourcing/002/domain.py:api"
```

Manual snapshots are useful after data migrations, bulk event imports, or
to pre-warm snapshots for performance-critical aggregates.

The same functionality is available via the CLI:

```bash
protean snapshot create --domain=my_domain --aggregate=User --identifier=abc-123
protean snapshot create --domain=my_domain --aggregate=User
protean snapshot create --domain=my_domain
```

See [CLI Snapshot Commands](../../reference/cli/data/snapshot.md) for full documentation.

## Temporal queries

Because all state changes are stored as events, event-sourced aggregates can
be reconstituted at any historical point. The repository's `get()` method
accepts two optional keyword arguments for this purpose:

- **`at_version=N`**: Replay events up to version `N` (0-indexed). Snapshots
  are used when the snapshot version is at or before the requested version.
  Otherwise events are replayed from the beginning. When a prune deleted an
  event in that range, the load raises `ObjectNotFoundError`.
- **`as_of=datetime`**: Replay only events whose write timestamp is on or
  before the given datetime. On a stream that holds every position from 0, snapshots
  are skipped, because a snapshot's creation time does not correspond to a
  specific aggregate state timestamp. On a pruned stream, the load finds the
  last kept event written by the given time and loads its version as
  `at_version` does. When a kept event before that one was written after the
  given time, the load raises `ObjectNotFoundError`.

A pruned stream is one that
[`protean eventstore prune`](../../reference/cli/data/eventstore.md#protean-eventstore-prune)
has trimmed, so positions are missing from it.

Temporal aggregates are marked as read-only: they have `_is_temporal = True`
and `raise_()` will refuse to accept new events with an `IncorrectUsageError`.
Temporal queries also bypass the Unit of Work's identity map to ensure
historical accuracy.

See [Temporal Queries](../../guides/change-state/temporal-queries.md) for the
practical guide with examples.

## Causation chain traversal

Every message in the event store carries a `correlation_id` (shared across the
full causal chain) and a `causation_id` (the `headers.id` of the immediate
parent message). The domain's event store service (`domain.event_store`)
provides three methods that use these links to traverse the causation graph.
The functions behind them live in `protean.infra.causation` and read any
adapter through its `EventStorePort` members. The adapters do not have these
methods.

All three methods scan `$all` (the global ordered stream) and filter by
`correlation_id` to build a working set. This is intentional: causation
traversal is a **debugging/inspection tool**, not a hot-path operation, so a
single full scan trades simplicity for generality.

### `trace_causation(message_id)`

Walks **up** from a target message to the root command by following
`causation_id` links. Returns a `list[Message]` ordered root-first,
target-last.

**Algorithm:** Build a `{headers.id: raw_msg}` index from the correlation
group. Starting from the target, follow `causation_id` pointers until reaching
a message with `causation_id=None` (the root). A `visited` set guards against
cycles. The chain is reversed at the end so the root is first.

### `trace_effects(message_id, *, recursive=True)`

Walks **down** from a message to find everything it caused. Returns effects in
chronological order (by `global_position`). The target message is **not**
included.

**Algorithm:** Build a reverse index `{causation_id: [children]}`. BFS from
the target message's `headers.id`, collecting children at each level. When
`recursive=False`, only direct children (one level) are returned.

### `build_causation_tree(correlation_id)`

Builds a `CausationNode` tree for an entire correlation group. Returns the
root node with `.children` recursively populated, or `None` if no messages
exist.

**Algorithm:** Build `{causation_id: [children]}` from the raw messages.
Identify root(s) as messages with `causation_id=None`. When no message has
`causation_id=None`, the roots are the messages whose `causation_id` points
outside the group, or the first message if none does. Recursively construct
`CausationNode` objects from the earliest root, with a `visited` set to
prevent infinite recursion when message IDs overlap between parent and child
(can happen with the MessageDB adapter in sync mode).

`CausationNode` is a dataclass with: `message_id`, `message_type`, `kind`
(`"EVENT"` or `"COMMAND"`), `stream`, `time` (from `isoformat()`, or
`str()` when the stored value has no `isoformat()`),
`global_position`, and `children`. The Observatory builds the same tree from
the same function and then fills in `handler`, `duration_ms` and `delta_ms`.

See [Correlation and Causation IDs](../../guides/observability/correlation-and-causation.md)
for the practical guide with code examples, and
[`protean events trace`](../../reference/cli/data/events.md#protean-events-trace)
for the CLI command.

## Projection rebuilding

Projections are read-optimized views maintained by projectors in response to
domain events. When a projector has a bug, or a new projection is added to an
existing system, the projection data must be rebuilt from scratch by replaying
all historical events through the projector handlers.

### Rebuild process

The rebuild performs three steps:

1. **Discover projectors**: `domain.projectors_for(projection_cls)` finds all
   projectors that target the given projection.
2. **Truncate projection data**: All existing data is cleared. Database-backed
   projections use the DAO's `delete_all()`; cache-backed projections use
   `remove_by_key_pattern()` with the pattern `cache.pattern_for()` returns.
3. **Replay events**: For each projector, events are read from all stream
   categories and merged by `global_position` to maintain cross-aggregate
   ordering. Each event is dispatched through `_handle()`, which converts the
   stored `Message` to a domain object (applying upcasters), looks up the `@on`
   handler, and executes it within a `UnitOfWork`.

### Cross-aggregate ordering

When a projector listens to multiple stream categories (e.g., both `user` and
`transaction`), events must be processed in the order they were originally
stored, not grouped by category. The rebuild reads all events from each
category, then sorts the combined list by `global_position` before dispatching.
Because of this sort, the rebuild processes a `Registered` event from the
`user` category before a subsequent `Transacted` event from the
`transaction` category.

### Error handling during replay

- **Unhandled event types**: Events whose type has no `@on` handler in the
  projector are skipped without an error. The projector's handler map has no
  entry for the event's type, so no method runs.
- **Unresolvable event types**: Events that cannot be converted to a domain
  object (deprecated types without upcaster chains) raise `ConfigurationError`,
  which is caught, logged as a warning, and counted as `events_skipped`.
- **Handler exceptions**: Other exceptions during handler execution are caught,
  logged, and skipped, the rebuild continues with the remaining events.

### Programmatic API

??? example "The domain this example uses"

    ```python
    --8<-- "concepts/internals/event-sourcing/003/domain.py:domain"
    ```

```python
--8<-- "concepts/internals/event-sourcing/003/domain.py:api"
```

The same functionality is available via the CLI:

```bash
protean projection rebuild --domain=my_domain --projection=Balances
protean projection rebuild --domain=my_domain
```

See [CLI Projection Commands](../../reference/cli/data/projection.md) for full documentation.
