# Event Sourcing

Event Sourcing is a pattern where the state of a system is derived by replaying a sequence of events, allowing complete reconstruction and auditing of past states.

[What Elements Do I Need?](https://docs.proteanhq.com/dev/guides/pathways/#what-elements-do-i-need) shows which elements Event Sourcing uses.

## Workflow

The Event Sourcing pathway describes the write side under [Request Flow](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/#request-flow).

A [query handler](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md) answers read requests from a projection.

## Snapshots shorten a load

A load of an event-sourced aggregate replays its events from the beginning. A snapshot holds the full state of the aggregate at one version, so a load replays only the events after it:

1. The load reads the snapshot stream of the aggregate, `{category}:snapshot-{id}`.
1. When a snapshot exists, Protean builds the aggregate from it and replays the later events.
1. When the number of new events reaches the [snapshot threshold](https://docs.proteanhq.com/dev/reference/configuration/#snapshot_threshold), a load of the latest version writes a new snapshot. A load that starts from a snapshot also needs at least two new events.

The event stream is the authoritative record, and a snapshot is an optimization. You can delete every snapshot and build them again, unless [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) has deleted events that a snapshot covers. On such a pruned stream, the snapshot is the only record of those events. Without it, a load raises `ObjectNotFoundError`, and `protean snapshot create` cannot rebuild it.

A snapshot holds each link to another aggregate, such as `customer_id`, on the aggregate and on its child entities. It leaves out a child entity's optional link to its parent, because the parent sets that link on load. It keeps a required one.

### The threshold trades loads against writes

| Threshold | Loads               | Snapshot writes | Choose it when                                                 |
| --------- | ------------------- | --------------- | -------------------------------------------------------------- |
| Lower     | Replay fewer events | More frequent   | You load the aggregate often, or its `@apply` methods are slow |
| Higher    | Replay more events  | Less frequent   | The aggregate's serialized state is large                      |

The threshold does not cap a load. When one save appends 100 events, the next load replays all 100.

### A load discards a snapshot that does not fit the class

A load discards a snapshot and rebuilds the aggregate from its events in each of these cases:

- The fields of the class changed, and the snapshot no longer matches them. A renamed field, a removed field and a new required field all have this effect.
- A value in the snapshot breaks a field check or a `post` invariant.
- The snapshot has no `_version`.
- The snapshot has no value for a time field of the aggregate or a child entity, such as the field that `created_at` names.
- The snapshot has no key for a field with a `default_factory` other than `list`, `set` or `dict`, in the aggregate, a child entity or a value object. The factory could give another value on each load.

When the replayed events reach the threshold, the load writes a snapshot that fits the class. On a pruned stream the early events are gone, so the load raises `ObjectNotFoundError` instead.

Protean discards the same snapshot again on each load in these cases:

- **Query at a version:** An `at_version` query asks for a version at or above the snapshot version.
- **Short stream:** The aggregate holds fewer events than the threshold.
- **Failed checks:** The aggregate fails its checks, so the load raises and writes no snapshot.
- **Object of a subclass:** A field holds an object of a subclass that adds a field to the declared class. The declared class refuses the added field in the snapshot.

Each discard logs a warning on the [`protean.snapshot`](https://docs.proteanhq.com/dev/reference/logging/#proteansnapshot) channel, with the aggregate name, its identifier and the reason.

[Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md) gives the steps to create a snapshot and to replace a stale one.

### A rebuilt aggregate is checked after the last event

Protean checks a rebuilt aggregate once, after the last event. The check covers every field and every `post` invariant, child entities included. When the aggregate fails, the load raises `ValidationError` and writes no snapshot. `create_snapshot()` does the same. When an invariant raises another error, such as `TypeError`, both raise that error.

A bulk run of `create_snapshots()` skips each aggregate that fails and leaves it out of the count. It logs one warning with the aggregate name, the identifier and the error. It also skips an aggregate whose invariant raises an error other than `ValidationError`, and the warning then holds the traceback.

## Past states of an aggregate

An event stream holds every change of its aggregate. A temporal query replays part of the stream, so it can answer "what was the state of this order yesterday?" with no extra storage. The result is a past state, and it is read-only, because a change can only follow the latest event.

A temporal query replays the events from the event store even when the current [Unit of Work](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#the-identity-map) holds the aggregate. The Unit of Work holds its latest state.

A temporal query writes no snapshot. It reads one only when the snapshot gives the correct past state:

- **`at_version`** uses a snapshot whose version is at or before the requested version. It skips a newer snapshot and replays the events from the beginning. When a prune deleted an event in that range, the replay raises `ObjectNotFoundError`. A load from an older snapshot raises it too when an event between the snapshot and the requested version is gone.
- **`as_of`** skips snapshots on a stream that holds every position from 0, and replays from the first event. The time at which a snapshot was written says nothing about the time of the state it holds. On a pruned stream, it loads the version of the last kept event written by the given time, as `at_version` does. The load raises `ObjectNotFoundError` when a kept event before that one was written after the given time, or when the prune deleted the event right after it.

A temporal query [checks the state](#checks-on-a-rebuilt-aggregate) after the last event it applies. A rule that you added after an event was stored can refuse a past state, even when the latest version passes.

[Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md) gives the steps.
