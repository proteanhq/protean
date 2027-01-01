# Event Upcasting

Here is how to read events that were stored before their class changed. You write an
upcaster, a class that converts an old payload to the current schema. To learn when Protean
runs an upcaster, see
[Events](../../concepts/building-blocks/events.md#upcasters).

## Define an upcaster {#defining-upcasters}

1. Change the event class, and increase its `__version__`.
2. Subclass `Upcaster`. Name the event in `event_type`, the stored version in
   `from_version`, and the next version in `to_version`. Put the class in the module of the
   event, or in an `upcasters.py` module beside it.
3. Write an `upcast()` method that takes the old payload as a dict and returns the new one.

```python
--8<-- "guides/consume-state/event-upcasting/001/domain.py:full"
```

Each value in the dict is in its stored form, such as text for a `datetime`. Protean calls
`upcast()` on every read of an old event, so use only the values in the payload. A
database query or a network call there slows down every read.

The [`Upcaster` reference][protean.Upcaster] lists every class keyword.

## Change the payload

### Add a required field {#scenario-1-adding-a-new-required-field}

Here version 1 of `OrderPlaced` has no `currency`:

```python
--8<-- "guides/consume-state/event-upcasting/002/domain.py:before"
```

Version 2 requires it:

```python
--8<-- "guides/consume-state/event-upcasting/001/domain.py:after"
```

Set the value that is true for every old event:

```python
--8<-- "guides/consume-state/event-upcasting/001/domain.py:upcaster"
```

### Split a field {#scenario-2-splitting-a-field}

Remove the old field from the payload, and add the new ones. Here `customer_name` becomes
`first_name` and `last_name`:

```python
--8<-- "guides/consume-state/event-upcasting/003/domain.py:current"

--8<-- "guides/consume-state/event-upcasting/003/domain.py:split-name"
```

`split(" ", 1)` splits on the first space only, so "Mary Ann Evans" becomes "Mary" and
"Ann Evans". A stored event without `customer_name` raises `DeserializationError`.

To rename a field without splitting it, leave out the upcaster and declare the new field
with [`renamed_from`](../../reference/fields/arguments.md#renamed_from).

### Move fields into a value object {#scenario-3-changing-data-structure}

Build a dict with the value object's fields:

```python
--8<-- "guides/consume-state/event-upcasting/003/domain.py:nest-address"
```

### Convert an event through several versions {#scenario-4-multi-step-chain}

Write one upcaster for each step. Protean runs them in order:

```python
--8<-- "guides/consume-state/event-upcasting/004/domain.py:chain"
```

A stored version 1 event goes through both upcasters, and a version 2 event goes through
the second one.

This example renames `amount` in the second step to show two steps together. A rename on
its own needs an upcaster only when it
[moves a Protobuf field number](../../patterns/event-versioning-and-evolution.md#renaming-a-field).

### Remove a field {#scenario-5-removing-an-obsolete-field}

Take the field out of the payload. By default, the current class refuses a field that it
does not declare:

```python
--8<-- "guides/consume-state/event-upcasting/005/domain.py:upcaster"
```

### Compute a field from the others {#scenario-6-computing-a-derived-field}

Calculate the value from the old payload:

```python
--8<-- "guides/consume-state/event-upcasting/006/domain.py:upcaster"
```

## Write handlers for the current version

Write each `@apply` method for the current schema only. Protean converts an old event
before the method receives it:

```python
--8<-- "guides/consume-state/event-upcasting/004/domain.py:aggregate"
```

Do the same in event handlers and projectors:

```python
--8<-- "guides/consume-state/event-upcasting/004/domain.py:handler"
```

## Test an upcaster

Create the upcaster, pass a stored payload to `upcast()`, and compare the returned dict.
Test each step on its own. Then create the event from the result of the last step, to check
that the payload fits the current class.

## Fix an error at startup {#validation-at-startup}

`domain.init()` raises `ConfigurationError` when it cannot match an upcaster to a
registered event, or when the upcasters of an event do not form one chain that ends at its
`__version__`:

- **"Duplicate upcaster"**: Two upcasters start at the same version. Delete one.
- **"does not converge"**: The versions form a cycle, or end at two versions. Add the
  missing step, or correct `to_version`.
- **"Cycle detected"**: Some versions form a cycle beside a chain that ends. Correct the
  `to_version` that points back.
- **"no event is registered with type string"**: The last `to_version` and the event's
  `__version__` differ, or the name in `event_type` matches no event. Change one of the
  versions, or correct the name.
- **"is another class"**: `event_type` is a class that the domain has not registered, and a
  registered event or command has the same name. Point `event_type` at the registered
  event.

The [`Upcaster` errors](../../reference/domain-elements/element-bases.md#upcaster-errors)
also cover a wrong option and a failed read.

## Fix a version gap {#version-gaps-protean-check}

A version gap is an older version of an event that no upcaster converts. An event at
version 3 with only a `2→3` upcaster has a gap at version 1. An event above version 1 with
no upcasters has a gap at every older version.

`domain.init()` accepts a gap. Reading a payload at that version raises
`DeserializationError`. Run `protean check` to find the gaps. It reports each event with a
gap as an [`UPCASTER_GAP`](../../reference/fitness-functions.md#upcaster-gap) warning that
names the versions.

- **Stored payloads exist at the version**: Add an upcaster that starts there.
- **No stored payload exists at the version**: Ignore the warning. This is the case when
  the version never reached production, or when a
  [migration](../../patterns/event-versioning-and-evolution.md#migration-strategies)
  rewrote its events to a later version.

## Choose another way when an upcaster does not fit

- **The meaning of the event changed**: Create a new event type.
- **You renamed the event class**: Keep the old class registered, because its name is part
  of the type of every stored event.
- **One event becomes two, or two become one**: Create new event types. An upcaster
  converts one event at a time. For the events already stored, raise compensating events or
  use the [copy-transform pattern](../../patterns/event-versioning-and-evolution.md#the-copy-transform-pattern).
- **The stored events must change**: Use a
  [migration strategy](../../patterns/event-versioning-and-evolution.md#migration-strategies).
  An upcaster never changes the event store.

The [decision guide](../../patterns/event-versioning-and-evolution.md#decision-guide) lists
the way to make each kind of change.

---

!!! seealso "See also"
    **Patterns:** [Event Versioning and Evolution](../../patterns/event-versioning-and-evolution.md): Strategies for evolving event schemas over time.

    **Related guides:**

    - [Evolving Events Over Time](../evolving-events.md): The broader event-evolution workflow, which covers upcasting together with `renamed_from` field renames, event `deprecated`/`superseded_by`, and opt-in lenient deserialization.
    - [Temporal Queries](../change-state/temporal-queries.md): Load aggregate state at a specific version or point in time.
