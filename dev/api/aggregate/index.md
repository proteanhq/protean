# Aggregate

Base class for aggregate root entities, the primary building block for modeling domain concepts that enforce consistency rules and manage state changes.

See [Aggregates guide](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md) for practical usage and [Aggregates concept](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) for design rationale.

Bases: `BaseEntity`

Base class for aggregate roots, which own a cluster of domain objects.

An aggregate enforces the consistency rules of its cluster and marks a transaction boundary. It is an entity that also carries a version for optimistic concurrency and raises the domain events of its cluster. An event-sourced aggregate rebuilds its state from those events. The Aggregates guide covers usage.

**Meta Options**

| Option              | Type               | Default                  | Description                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ------------------- | ------------------ | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`          | `bool`             | `False`                  | When `True`, the class is a base for other aggregates, and creating an instance raises `NotSupportedError`.                                                                                                                                                                                                                                                                                                                                       |
| `auto_add_id_field` | `bool`             | `True`                   | Whether Protean adds an `id` identity field when no field sets `identifier=True`.                                                                                                                                                                                                                                                                                                                                                                 |
| `fact_events`       | `bool`             | `False`                  | When `True`, saving a new aggregate, or one whose fields or child entities changed, raises a fact event that carries its full state. A save with only pending events raises none.                                                                                                                                                                                                                                                                 |
| `indexes`           | `tuple` of `Index` | `()`                     | Indexes the persistence layer creates for the aggregate's table. A raw SQL index from `Index.from_sql` raises `IncorrectUsageError`, because it belongs in a database model's `indexes`.                                                                                                                                                                                                                                                          |
| `event_sourced`     | `bool`             | `False`                  | When `True`, Protean stores the aggregate as its events and rebuilds its state by replaying them.                                                                                                                                                                                                                                                                                                                                                 |
| `database`          | `str`              | `"default"`              | The `[databases.*]` entry that persists the aggregate.                                                                                                                                                                                                                                                                                                                                                                                            |
| `schema_name`       | `str`              | Class name in snake case | The table or collection name Protean derives and stores on `meta_`. A database model's `schema_name` sets the table name, and passing `schema_name` here raises `ConfigurationError`.                                                                                                                                                                                                                                                             |
| `stream_category`   | `str`              | Class name in snake case | The stream category of the aggregate's events and commands. Registration adds the `<domain name>::` prefix.                                                                                                                                                                                                                                                                                                                                       |
| `limit`             | `int`              | `100`                    | The number of records a query returns when it sets no limit. `None` or a negative value removes the limit.                                                                                                                                                                                                                                                                                                                                        |
| `suppress_checks`   | `tuple` of `str`   | `()`                     | Diagnostic codes that `protean check` does not report for this aggregate.                                                                                                                                                                                                                                                                                                                                                                         |
| `reserved`          | `tuple` of `str`   | `()`                     | Names of removed fields that no field may use again. Registration raises `IncorrectUsageError` when a declared field uses one. On an event-sourced aggregate, `protean ir diff` rates the removal of a reserved field as safe. Replay drops an assignment to a reserved name, a call to its `add_<name>` or `remove_<name>` helper, and a list call that changes it, such as `append` or `remove`, with the child entities those calls would add. |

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

    with _undo_joins_on_failure(self):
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
    copied._atomic_snapshots = []
    # Event replay and an open ``atomic_change`` block reset these flags on
    # this aggregate only.
    copied._disable_invariant_checks = False
    copied._replaying = False
    return copied
```

## raise\_

```
raise_(event: Any) -> None
```

Raise a domain event on this aggregate.

Enriches the event with metadata (identity, stream, sequence, checksum) and appends it to `self._events`.

On an event-sourced aggregate, the event's `@apply` handler then runs. If any step raises (an enricher, the handler, or an invariant check around it), `_events`, `_version` and `_event_position` go back to their values from before the call and the error propagates. When an invariant check fails, `atomic_change` also undoes the field changes the handler made. When the handler raises its own error, its field changes stay.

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
    its own error, its field changes stay.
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

The first event's `@apply` handler must set every field, including the identity.

| RAISES                | DESCRIPTION      |
| --------------------- | ---------------- |
| `IncorrectUsageError` | events is empty. |

Source code in `src/protean/core/aggregate.py`

```
@classmethod
def from_events(cls, events: list[Any]) -> typing.Self:
    """Rebuild an event-sourced aggregate from its events.

    The first event's ``@apply`` handler must set every field, including
    the identity.

    Raises:
        IncorrectUsageError: ``events`` is empty.
    """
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

## atomic_change

See [Atomic Changes](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes) for usage. [`invariant`](https://docs.proteanhq.com/dev/api/entity/#invariant) declares the checks that the block turns off.

Context manager that turns off invariant checks on an aggregate inside the block.

On exit, the block checks each status field of the aggregate and of its child entities, from the field's value at entry to its value at exit. Batched changes, and the `@apply` handlers of an event-sourced aggregate, then count as one transition.

When the checks on exit fail, the aggregate, its child entities, and the children linked inside the block go back to their state from block entry. Events raised inside the block are discarded, and `_version` and `_event_position` go back to their values from block entry. An exception raised by the block body does not undo the block's changes.

A save of the aggregate, or of one of its entities, inside the block raises `IncorrectUsageError`. So does a `UnitOfWork` commit after `repository.add()` saved the aggregate. Save and commit after the block exits. When the error leaves the block and the exit check also fails, the block undoes its changes and raises the `IncorrectUsageError`. `DAO.delete()`, `DAO.update_all()` and `DAO.delete_all()` run no such check, so a row deleted inside the block stays deleted when the exit check fails.

| PARAMETER   | DESCRIPTION                                                               |
| ----------- | ------------------------------------------------------------------------- |
| `aggregate` | The aggregate whose invariant checks the block turns off. **TYPE:** `Any` |

Source code in `src/protean/core/aggregate.py`

```
def __init__(self, aggregate: Any) -> None:
    self.aggregate = aggregate
    self._entity_snapshots: list[_EntitySnapshot] = []
    self._event_mark: tuple[int, int, int] = (0, 0, 0)
    self._checks_were_disabled = False
    self._stamps: tuple[_ApplyRun, dict[int, Any]] | None = None
```
