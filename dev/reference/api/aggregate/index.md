# Aggregate

Base class for aggregate root entities, the primary building block for modeling domain concepts that enforce consistency rules and manage state changes.

See [Aggregates guide](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md) for practical usage and [Aggregates concept](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) for design rationale.

Bases: `Entity`

Base class for aggregate roots, which own a cluster of domain objects.

An aggregate enforces the consistency rules of its cluster and marks a transaction boundary. It is an entity that also carries a version for optimistic concurrency and raises the domain events of its cluster. An event-sourced aggregate rebuilds its state from those events. The Aggregates guide covers usage.

**Meta Options**

| Option              | Type               | Default                  | Description                                                                                                                                                                                                                                                                                                                                                                                                       |
| ------------------- | ------------------ | ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`          | `bool`             | `False`                  | When `True`, the class is a base for other aggregates, and creating an instance raises `NotSupportedError`.                                                                                                                                                                                                                                                                                                       |
| `auto_add_id_field` | `bool`             | `True`                   | Whether Protean adds an `id` identity field when no field sets `identifier=True`.                                                                                                                                                                                                                                                                                                                                 |
| `fact_events`       | `bool`             | `False`                  | When `True`, a save raises a fact event that carries the aggregate's full state. An event-sourced aggregate gets one on each save with new events. A state-stored aggregate gets one when it is new, or when its fields or child entities changed. A state-stored save with only pending events raises none, unless an earlier save of the same object stored its row and failed before it raised the fact event. |
| `indexes`           | `tuple` of `Index` | `()`                     | Indexes the persistence layer creates for the aggregate's table. A raw SQL index from `Index.from_sql` raises `IncorrectUsageError`, because it belongs in a database model's `indexes`.                                                                                                                                                                                                                          |
| `event_sourced`     | `bool`             | `False`                  | When `True`, Protean stores the aggregate as its events and rebuilds its state by replaying them.                                                                                                                                                                                                                                                                                                                 |
| `database`          | `str`              | `"default"`              | The `[databases.*]` entry that persists the aggregate.                                                                                                                                                                                                                                                                                                                                                            |
| `schema_name`       | `str`              | Class name in snake case | The table or collection name Protean derives and stores on `meta_`. A database model's `schema_name` sets the table name, and passing `schema_name` here raises `ConfigurationError`.                                                                                                                                                                                                                             |
| `stream_category`   | `str`              | Class name in snake case | The stream category of the aggregate's events and commands. Registration adds the `<domain name>::` prefix.                                                                                                                                                                                                                                                                                                       |
| `limit`             | `int`              | `100`                    | The number of records a query returns when it sets no limit. `None` or a negative value removes the limit.                                                                                                                                                                                                                                                                                                        |
| `suppress_checks`   | `tuple` of `str`   | `()`                     | Diagnostic codes that `protean check` does not report for this aggregate.                                                                                                                                                                                                                                                                                                                                         |
| `reserved`          | `tuple` of `str`   | `()`                     | Names of removed fields that no field may use again. Registration raises `IncorrectUsageError` when a declared field uses one. On an event-sourced aggregate, `protean ir diff` rates the removal of a reserved field as safe. Replay drops an assignment to a reserved name and a list call that changes it, such as `append` or `remove`, with the child entities the call would add.                           |

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values. **TYPE:** `Any` **DEFAULT:** `{}`                                         |

| RAISES      | DESCRIPTION                      |
| ----------- | -------------------------------- |
| `TypeError` | A positional argument is passed. |

Source code in `src/protean/core/aggregate.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    # ``_version`` is a private attribute, and ``extra="forbid"`` would
    # reject it. This method removes it from the kwargs before Pydantic
    # init.
    version = kwargs.pop("_version", None)
    if version is None:
        version = -1

    super().__init__(**kwargs)

    self._version = version

    self._set_root_and_owner(self, self)

    self._next_version = self._version + 1
```

## __copy__

```
__copy__() -> Self
```

Return a shallow copy that is its own root and has its own state and events.

The copy holds the same child entities, which keep their root and owner.

Source code in `src/protean/core/aggregate.py`

```
@override
def __copy__(self) -> typing.Self:
    """Return a shallow copy that is its own root and has its own state and events.

    The copy holds the same child entities, which keep their root and owner.
    """
    copied = super().__copy__()
    # ``_set_root_and_owner`` would also make the copy the root of the
    # shared children.
    copied._root = copied
    copied._owner = copied
    copied._events = list(self._events)
    return copied
```

## raise\_

```
raise_(event: Any) -> None
```

Raise a domain event on this aggregate.

Enriches the event with metadata (identity, stream, sequence, checksum) and appends it to `self._events`.

On an event-sourced aggregate, the event's `@apply` handler then runs. If any step raises (an enricher, the handler, or an invariant check around it), `_events`, `_version` and `_event_position` go back to their values from before the call and the error propagates. When an invariant check fails, `atomic_change` also undoes the field changes the handler made. When the handler raises its own error while it runs on this aggregate, its field changes stay, except a change of the identifier by the first event's handler. When the handler breaks a `post` invariant on this aggregate and then raises, the error of the invariant replaces the handler's error, and the field changes are undone.

The first event on an event-sourced aggregate must set the identifier, whatever its default. It must also set every other field that refuses `None` and has no constant default and no `list`, `set` or `dict` factory. A time field takes the event's time. The state the event gives a blank aggregate must also pass every field check and every `post` invariant, as on a load. A second `raise_()` call after the first one returns cannot repair that state. A fact event is not checked.

The first event's handler runs once when each value of the aggregate has the type of a blank aggregate's value and equals (`==`) it, the aggregate holds no child entity, and the constructor received no identifier. An identifier that Protean generated or that `_create_new()` set does not count as a difference. In every other case the handler runs twice, first on a blank aggregate. An error that the handler raises in that first run propagates unchanged, whatever invariant the handler broke, and leaves this aggregate's fields unchanged. The identifier, even one with a constant default, reads as `None` in the handler until the handler assigns it. A load starts it with `None` too.

| RAISES                  | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                    |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError`    | The event belongs to another aggregate.                                                                                                                                                                                                                                                                                                                        |
| `IncorrectUsageError`   | The aggregate was loaded at a version or a time, or the event has no @apply handler. Also raised when a post invariant saves the aggregate after the handler ran. For the first event, the post invariants also run on a copy of the aggregate. This check does not cover a save of that copy, which can store an event that the invariant raised on the copy. |
| `InvalidOperationError` | The handler assigns an identifier other than the one the aggregate holds.                                                                                                                                                                                                                                                                                      |
| `ValidationError`       | The first event leaves such a field unset or gives a state that a load refuses, or an invariant or a field check fails.                                                                                                                                                                                                                                        |

Source code in `src/protean/core/aggregate.py`

```
@override
def raise_(self, event: Any) -> None:
    """Raise a domain event on this aggregate.

    Enriches the event with metadata (identity, stream, sequence,
    checksum) and appends it to ``self._events``.

    On an event-sourced aggregate, the event's ``@apply`` handler then
    runs. If any step raises (an enricher, the handler, or an invariant
    check around it), ``_events``, ``_version`` and ``_event_position``
    go back to their values from before the call and the error
    propagates. When an invariant check fails, ``atomic_change`` also
    undoes the field changes the handler made. When the handler raises
    its own error while it runs on this aggregate, its field changes stay,
    except a change of the identifier by the first event's handler. When
    the handler breaks a ``post`` invariant on this aggregate and then
    raises, the error of the invariant replaces the handler's error, and
    the field changes are undone.

    The first event on an event-sourced aggregate must set the identifier,
    whatever its default. It must also set every other field that refuses
    ``None`` and has no constant default and no ``list``, ``set`` or ``dict``
    factory. A time field takes the event's time. The state the event gives a blank aggregate must also
    pass every field check and every ``post`` invariant, as on a load. A
    second ``raise_()`` call after the first one returns cannot repair that
    state. A fact event is not checked.

    The first event's handler runs once when each value of the aggregate has
    the type of a blank aggregate's value and equals (``==``) it, the
    aggregate holds no child entity, and the constructor received no
    identifier. An identifier that Protean generated or that
    ``_create_new()`` set does not count as a difference. In every other case
    the handler runs twice, first on a blank aggregate. An error that the
    handler raises in that first run propagates unchanged, whatever
    invariant the handler broke, and leaves this aggregate's fields
    unchanged. The identifier, even one with a constant default, reads as
    ``None`` in the handler until the handler assigns it. A load starts it
    with ``None`` too.

    Raises:
        ConfigurationError: The event belongs to another aggregate.
        IncorrectUsageError: The aggregate was loaded at a version or a
            time, or the event has no ``@apply`` handler. Also raised when
            a ``post`` invariant saves the aggregate after the handler ran.
            For the first event, the ``post`` invariants also run on a
            copy of the aggregate. This check does not cover a save of
            that copy, which can store an event that the invariant raised
            on the copy.
        InvalidOperationError: The handler assigns an identifier other than
            the one the aggregate holds.
        ValidationError: The first event leaves such a field unset or gives
            a state that a load refuses, or an invariant or a field check
            fails.
    """
    if self._is_temporal:
        raise IncorrectUsageError(
            "Cannot raise events on a temporally-loaded aggregate. "
            "Temporal aggregates are read-only."
        )

    if event.meta_.part_of != self.__class__:
        raise ConfigurationError(
            f"Event `{event.__class__.__name__}` is not associated with"
            f" aggregate `{self.__class__.__name__}`"
        )

    self._warn_if_deprecated(event.__class__)

    id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
    identifier = getattr(self, id_field_name) if id_field_name else None
    if identifier is None:
        # The creation handler can raise this event before it assigns the
        # identifier.
        identifier = self._held_identity

    if event.__class__.meta_.is_fact_event:
        stream = f"{self.meta_.stream_category}-fact-{identifier}"
    else:
        stream = f"{self.meta_.stream_category}-{identifier}"

    # Anything below can raise: an enricher, the metadata build, the
    # @apply handler or an invariant check around it.
    mark = self._event_mark()
    try:
        self._record_event(event, stream)
    except BaseException:
        self._rewind_events(mark)
        raise
```

## from_events

```
from_events(events: list[Any]) -> Self
```

Rebuild an event-sourced aggregate from its events.

The aggregate starts with each constant default and an empty collection for each `list`, `set` or `dict` factory. Every other field starts with `None`. So does the identifier, whatever its default. A `timestamp()` field takes its value from the time of an event. After the last event, no field that refuses `None` may hold `None`.

Invariants are off while the events apply. After the last event, every field check and every `post` invariant of the aggregate and its child entities runs once. No `pre` invariant runs.

| RAISES                | DESCRIPTION                                                                                                                                                                 |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | events is empty.                                                                                                                                                            |
| `ValidationError`     | A field that refuses None holds None after the last event, the final state fails a field check or a post invariant, or an @apply handler assigns a value the field refuses. |

Source code in `src/protean/core/aggregate.py`

```
@classmethod
def from_events(cls, events: list[Any]) -> typing.Self:
    """Rebuild an event-sourced aggregate from its events.

    The aggregate starts with each constant default and an empty collection
    for each ``list``, ``set`` or ``dict`` factory. Every other field
    starts with ``None``. So does the identifier, whatever its default. A
    ``timestamp()`` field takes its value from the time of an event. After
    the last event, no field that refuses ``None`` may hold ``None``.

    Invariants are off while the events apply. After the last event, every
    field check and every ``post`` invariant of the aggregate and its child
    entities runs once. No ``pre`` invariant runs.

    Raises:
        IncorrectUsageError: ``events`` is empty.
        ValidationError: A field that refuses ``None`` holds ``None`` after
            the last event, the final state fails a field check or a
            ``post`` invariant, or an ``@apply`` handler assigns a value
            the field refuses.
    """
    if not events:
        raise IncorrectUsageError(
            f"Cannot reconstitute `{cls.__name__}` from an empty event list"
        )

    aggregate = cls._replay(events)
    aggregate._check_replayed_state()
    aggregate._disable_invariant_checks = False
    return aggregate
```

## atomic_change

See [Change several fields together](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes) for usage. [`invariant`](https://docs.proteanhq.com/dev/reference/api/entity/#invariant) declares the checks that the block turns off.

Context manager that checks an aggregate's invariants once around several changes.

Entering the block runs the `pre` invariants, and a failure raises before the body runs. An assignment or a list call inside the block runs no invariant. Leaving the block runs the `post` invariants.

On exit, the block also checks each status field of the aggregate and of its child entities, from the field's value at entry to its value at exit. Batched changes, and the `@apply` handlers of an event-sourced aggregate, then count as one transition.

A block nested in another one on the same aggregate skips the `pre` invariants, and runs its own `post` invariants and status checks when it exits. On an event-sourced aggregate, `raise_()` opens such a block for each event that is not a fact event.

When the checks on exit fail, the aggregate, its child entities, and the children linked inside the block go back to their state from block entry. Events raised inside the block are discarded, and `_version` and `_event_position` go back to their values from block entry. When the block body raises, the block checks no status field on exit and runs the `post` invariants. When they pass, the changes stay and the exception propagates. When one fails, the block undoes its changes, and the error of the invariant replaces the exception from the body.

A save of the aggregate, or of one of its entities, inside the block or inside a `post` invariant that runs as the block exits raises `IncorrectUsageError`. So does a `UnitOfWork` commit after `repository.add()` saved the aggregate. Save and commit after the block exits. When the error leaves the block and the exit check also fails, the block undoes its changes and raises the `IncorrectUsageError`. `DAO.delete()`, `DAO.update_all()` and `DAO.delete_all()` run no such check, so a row deleted inside the block stays deleted when the exit check fails.

| PARAMETER   | DESCRIPTION                                           |
| ----------- | ----------------------------------------------------- |
| `aggregate` | The aggregate that the block changes. **TYPE:** `Any` |

Source code in `src/protean/core/aggregate.py`

```
def __init__(self, aggregate: Any) -> None:
    self.aggregate = aggregate
    self._entity_snapshots: list[_EntitySnapshot] = []
    self._event_mark: _EventMark = ([], 0, 0)
    self._checks_were_disabled = False
    self._stamps: tuple[_ApplyRun, dict[int, Any]] | None = None
```
