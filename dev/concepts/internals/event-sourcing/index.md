# Event Sourcing Internals

An event-sourced aggregate keeps no stored state of its own. It records what happened, and derives its state by replaying those events. Three mechanisms make that work: `raise_()` triggers the `@apply` handlers, reconstruction replays a stream to rebuild an instance, and version tracking keeps the aggregate and its stream in step.

## The Single Source of Truth

The central design principle: **`@apply` handlers are the only place where event-sourced aggregate state is mutated.** Both the live path (processing commands) and the replay path (loading from event store) call the same `@apply` handlers, which removes an entire class of bugs where live behavior diverges from replay behavior.

```
Live path:    business_method() → raise_() → @apply handler → state mutated
Replay path:  from_events()    → _apply()  → @apply handler → state mutated
```

Protean enforces the rule. A field change outside an `@apply` handler raises `IncorrectUsageError`, on the aggregate and on each of its entities. An in-place change to a list, dict or set field counts as a field change, and so does a call such as `self.items.append(item)` on a list of child entities.

## `raise_()` for Event-Sourced Aggregates

When `raise_()` is called on an event-sourced aggregate, it performs these steps in order:

1. **Validate** the event is associated with this aggregate
1. **Increment** `_version` (for non-fact events)
1. **Build metadata**: Identity, stream name, sequence ID, headers, checksum
1. **Append** the enriched event to `_events`
1. **Invoke `@apply` handler**: Wrapped in `atomic_change()` so invariants are checked before and after the handler runs. At the first event, [the checks of a load](#the-first-event) come before the `post` invariants

Step 5 is the key difference from non-ES aggregates, where `raise_()` only collects events without calling handlers.

If any of steps 2 to 5 raises, `raise_()` sets `_version` and `_event_position` back to their values from before the call, removes the event from `_events`, and re-raises the error. That covers a failing event enricher as well as the `@apply` handler and the invariant checks around it. Events the handler raised itself are removed too. When an invariant check or a first-event check fails, the field changes the handler made are undone too. When the handler raises its own error while it runs on the aggregate itself, its field changes stay in place. The identifier goes back to its earlier value when the first event's handler raises. When the handler breaks a `post` invariant on the aggregate itself and then raises its own error, the error of the invariant replaces that error, and the field changes are undone. An error from the handler's run on a blank aggregate reaches the caller unchanged.

```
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

Fact events are excluded because they are auto-generated snapshots that don't carry domain semantics. They don't have `@apply` handlers.

### The first event

The first event of a new aggregate must set every field that a rebuild needs. When a field that refuses `None` still holds `None` after that event, `raise_()` raises `ValidationError` keyed by the field, and the event is never saved. The identifier counts too, because a rebuild takes it from the event.

`raise_()` then runs the [final check](#from_eventsevents) of a rebuild on the same state. A failed field check or `post` invariant raises, and the event is never saved. A new stream can therefore load after its first event. A second `raise_()` call after the first one returns cannot repair the state, even inside one `atomic_change` block.

Protean runs these checks on the state that the event gives a blank aggregate. An aggregate that already holds other values cannot show what a load would restore, because the event may leave those values out. `raise_()` compares the aggregate with a new blank one:

- **Values of the same type that are equal (`==`), and no child entity:** The `@apply` handler runs once, on the aggregate itself. An unchanged aggregate from `_create_new()` takes this path when each constant default equals a copy of itself. A default of `float("nan")` does not, so the handler runs twice.
- **Other values, a child entity, or an identifier passed to the constructor:** The `@apply` handler runs twice. `raise_()` applies the event to the blank aggregate first, and then to the aggregate itself. Both runs start with `None` in the identifier, even when the identifier has a constant default.

The comparison ignores an identifier that Protean generated or that `_create_new()` set. The identifier reads as `None` in the first event's handler until the handler assigns it. A load also starts the identifier with `None`, whatever its default. A value the handler builds from the identifier is therefore the same on both paths.

Protean sets each `timestamp()` field from the event's `headers.time` before the handler runs, so the event does not need to carry it.

## `_apply_handler()` vs `_apply()`

These two methods serve different roles:

### `_apply_handler(event)`

Invokes the registered `@apply` handler(s) for an event **without** touching `_version`. This is the shared core used by both paths:

- Called by `raise_()` during live operations (version already incremented by `raise_()` before the handler runs)
- Called by `_apply()` during replay (version incremented by `_apply()` after the handler runs)

Raises `IncorrectUsageError` (`No @apply handler registered for event ...`) if no handler is registered.

### `_apply(event)`

The replay-specific method. Sets `_replaying` for the duration of the handler, calls `_apply_handler()`, restores the previous `_replaying` value in a `finally` block, then increments `_version`. Used exclusively during aggregate reconstitution from events:

```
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

`_replaying` is the replay-only signal that lets an assignment to a [`reserved`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md) (removed) field name drop instead of raising. `Aggregate.__getattr__` reads the same flag: while it is set, the list calls `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` on a reserved name do nothing, and `pop` returns `None`. The child entities that those calls would have added are not rebuilt. Reading, comparing or reordering the list, as `len()`, iteration, `==` and `sort()` do, raises an `AttributeError` that names the field. `is None` and `isinstance()` on the name return `False`. The live `raise_()` path calls `_apply_handler()` directly and never sets the flag, so a live write or list call on a removed field still raises.

## Aggregate Construction

### `_create_for_reconstitution()`

Creates a blank aggregate instance for event replay. It uses `__new__` to skip `__init__`, so the constructor's checks do not run on the instance. Pydantic converts each constant default it uses to its field's type and runs the field's validators on it. A default that fails them stays unconverted, because an event may still replace it. The method takes these steps:

1. Creates instance via `cls.__new__(cls)`
1. Initializes Pydantic internals (`__dict__`, `__pydantic_extra__`, etc.)
1. Sets private attributes with defaults (`_version=-1`, `_events=[]`, etc.)
1. **Suppresses invariant checks** (`_disable_invariant_checks=True`). Intermediate states during replay may violate invariants that will be satisfied once all events are applied
1. Gives each model field its starting value:
   - The identifier holds `None`, even when it declares a constant default. The creation event sets it, and an identifier that holds a value refuses another
   - Any other field with a constant default holds that value. A validator that reads other fields through `info.data` finds none of them
   - A field with a `list`, `set` or `dict` factory holds a new empty collection
   - Every other field holds `None`
1. Sets each shadow field that holds another element's identifier to `None`
1. Discovers invariants from the MRO

`_create_for_reconstitution()` calls no other factory and generates no identity. A factory such as `datetime.date.today` returns another value on another day, so each load would give a different state. The creation event carries the value of such a field.

A child entity or value object that an `@apply` handler builds goes through its constructor. Each load then calls the factories of that object and generates an identifier for a child that gets none. Carry those values on the event, and pass them to the object in the handler.

`_create_for_reconstitution()` follows the same pattern as the `Entity.__deepcopy__` method.

### `_create_new(**identity_kwargs)`

Used by factory methods to create a new ES aggregate with identity:

1. Raises `IncorrectUsageError` if a Pydantic `@field_validator` or `@validator` names the identifier or `"*"`, or if the class has a `model_config` that differs from the one Protean sets
1. Calls `_create_for_reconstitution()` to get a blank aggregate
1. **Enables invariant checks** (`_disable_invariant_checks=False`)
1. Sets the identity from `identity_kwargs`. When they hold no identity, the identifier's `default_factory` supplies it. With neither, a `field(identifier=True)` identifier raises `ValidationError`, and `_generate_identity()` supplies any other identifier

The aggregate holds the starting values of `_create_for_reconstitution()`. The creation event's `@apply` handler sets the rest of the state when the factory calls `raise_()`:

```
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_name: str


class OrderConfirmed(Event, part_of="Order"):
    order_id: str


class Order(Aggregate, event_sourced=True):
    customer_name: str
    status: str

    @classmethod
    def place(cls, customer_name):
        order = cls._create_new()
        order.raise_(
            OrderPlaced(
                order_id=str(order.id),
                customer_name=customer_name,
            )
        )
        return order

    def confirm(self):
        self.raise_(OrderConfirmed(order_id=str(self.id)))

    @apply
    def placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.status = "PLACED"

    @apply
    def confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"
```

### `from_events(events)`

Reconstructs an aggregate from a list of stored events:

1. Raises `IncorrectUsageError` if the list is empty
1. Calls `_create_for_reconstitution()` to get a blank aggregate
1. Applies each event via `_apply()` (handler + version increment)
1. Checks the state after the last event
1. Enables invariant checks

```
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
    aggregate._check_replayed_state()
    aggregate._disable_invariant_checks = False
    return aggregate
```

The final check has two steps:

1. It raises one `ValidationError` that names every field that refuses `None` and still holds `None`.
1. It builds a copy of the aggregate in the [rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode) of `from_dict` and discards the copy. The build runs every field check and every `post` invariant, child entities included.

Protean builds the copy from the values of `to_dict()`. It leaves out a child entity's optional link to its parent and keeps a required one. It also leaves out every [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) value. An invariant that reads one gets a newly computed value. The copy holds no events and no private attributes. A child entity's invariant runs while the child's `_root` is `None`. A field can hold an object of a subclass of its declared class. The check builds that object as its own class.

The check runs once per rebuild. A state in the middle of the stream may break a rule, because a later event can repair it. No `pre` invariant runs, because a `pre` invariant guards a change and each stored change already passed it.

## Version Tracking

Version management is split between the live path and replay path to avoid double-incrementing:

| Path                | Who increments `_version` | When                              |
| ------------------- | ------------------------- | --------------------------------- |
| Live (`raise_()`)   | `raise_()` itself         | Before calling `_apply_handler()` |
| Replay (`_apply()`) | `_apply()`                | After calling `_apply_handler()`  |

With this split, Protean increments the version exactly once for each event, on either path.

## Invariant Checking

During live operations, `raise_()` wraps the `@apply` call in `atomic_change()`. This context manager:

1. Runs `_precheck()` before the handler (pre-invariants)
1. Suppresses per-field invariant checks during the handler
1. Runs `_postcheck()` after the handler (post-invariants)

During replay, Protean turns off the invariant checks of the aggregate and of the entities it holds (`_disable_invariant_checks=True`). Intermediate states may violate invariants that hold only after all events are applied. After the last event, `from_events()` runs the [final check](#from_eventsevents) and turns the checks on again.

A shallow copy of a child entity, from `copy.copy(item)` or `item.model_copy()`, belongs to no aggregate. When `item` has joined an aggregate, an assignment to a simple field of the copy runs the invariants of the item, in a live `@apply` call and during replay.

## Association Handling for ES Aggregates

Event-sourced aggregates don't have traditional database tables for child entities. When a child entity field's cache misses during a `__get__` call on an ES aggregate, the framework skips the database query. With no children, a `list[Child]` field reads as an empty list, and a `Child | None` field reads as `None`. `Association.__get__` makes this check.

An `@apply` handler changes the child entities of an ES aggregate. It assigns a child entity field, or calls a method such as `append` on the list of a `list[Child]` field. On an aggregate that is already built, each of these raises `IncorrectUsageError` outside an `@apply` handler.

## Event Upcasting

When the event store contains events from older schema versions, the upcasting system transparently transforms them to the current schema before they reach `@apply` handlers. This happens during `Message.to_domain_object()`, which is called by `load_aggregate()` for every event in the stream.

See [Event Upcasting Internals](https://docs.proteanhq.com/dev/concepts/internals/event-upcasting/index.md) for the full architecture, chain building algorithm, and integration details.

## Snapshots

### Automatic Snapshots

Protean writes each snapshot to the snapshot stream, `{category}:snapshot-{identifier}`. A snapshot holds the values of `to_dict()`. It leaves out every [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) value, because a load computes the value again. It also leaves out a child entity's optional link to its parent, because the parent sets that link on load. It keeps a required one. The snapshot has the type `"SNAPSHOT"`.

A load that starts from a snapshot applies the later events and then runs the [final check](#from_eventsevents) once. When the snapshot has no later events, the load skips the final check, because the rebuild mode of `from_dict` already checked the snapshot's values. [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#snapshots) describes when a load reads or writes a snapshot, and [`snapshot_threshold`](https://docs.proteanhq.com/dev/reference/configuration/#snapshot_threshold) sets how often a load writes one.

### Manual Snapshots

A manual snapshot ignores the threshold and replays the entire event stream. Manual snapshots are useful after data migrations or bulk event imports, or to write snapshots before the first load of a performance-critical aggregate. See [`protean snapshot`](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md) for the commands, the Python methods and how the command treats a pruned stream.

## Temporal queries

The repository's `get()` takes `at_version` or `as_of` to rebuild an event-sourced aggregate at a past point, and marks the result with `_is_temporal = True`. See [Past states of an aggregate](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#past-states) for the read-only rule, the use of snapshots and the identity map bypass.

## Causation chain traversal

Every message in the event store carries a `correlation_id` (shared across the full causal chain) and a `causation_id` (the `headers.id` of the immediate parent message). The domain's event store service (`domain.event_store`) provides three methods that use these links to traverse the causation graph. The functions behind them live in `protean.infra.causation` and read any adapter through its `EventStorePort` members. The adapters do not have these methods.

All three methods scan `$all` (the global ordered stream) and filter by `correlation_id` to build a working set. This is intentional: causation traversal is a **debugging/inspection tool**, not a hot-path operation, so a single full scan trades simplicity for generality.

### `trace_causation(message_id)`

Walks **up** from a target message to the root command by following `causation_id` links. Returns a `list[Message]` ordered root-first, target-last.

**Algorithm:** Build a `{headers.id: raw_msg}` index from the correlation group. Starting from the target, follow `causation_id` pointers until reaching a message with `causation_id=None` (the root). A `visited` set guards against cycles. The chain is reversed at the end so the root is first.

### `trace_effects(message_id, *, recursive=True)`

Walks **down** from a message to find everything it caused. Returns effects in chronological order (by `global_position`). The target message is **not** included.

**Algorithm:** Build a reverse index `{causation_id: [children]}`. BFS from the target message's `headers.id`, collecting children at each level. When `recursive=False`, only direct children (one level) are returned.

### `build_causation_tree(correlation_id)`

Builds a `CausationNode` tree for an entire correlation group. Returns the root node with `.children` recursively populated, or `None` if no messages exist.

**Algorithm:** Build `{causation_id: [children]}` from the raw messages. Identify root(s) as messages with `causation_id=None`. When no message has `causation_id=None`, the roots are the messages whose `causation_id` points outside the group, or the first message if none does. Recursively construct `CausationNode` objects from the earliest root, with a `visited` set to prevent infinite recursion when message IDs overlap between parent and child (can happen with the MessageDB adapter in sync mode).

`CausationNode` is a dataclass with: `message_id`, `message_type`, `kind` (`"EVENT"` or `"COMMAND"`), `stream`, `time` (from `isoformat()`, or `str()` when the stored value has no `isoformat()`), `global_position`, and `children`. The Observatory builds the same tree from the same function and then fills in `handler`, `duration_ms` and `delta_ms`.

See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) for the practical guide with code examples, and [`protean events trace`](https://docs.proteanhq.com/dev/reference/cli/data/events/#protean-events-trace) for the CLI command.

## Projection rebuilding

See [`protean projection`](https://docs.proteanhq.com/dev/reference/cli/data/projection/#how-it-works) for how a rebuild runs.
