# ADR-0054: Refuse a field change outside `@apply` on an event-sourced aggregate

**Status:** Accepted

**Date:** December 2026

## Context

Before this decision, code could assign or delete a field of an event-sourced
aggregate, or of an entity inside it, outside an `@apply` handler. It could
also change a list, dict or set field in place, or call `add_<field>()` and
`remove_<field>()`. The change held in memory and raised no error.

The event-sourced repository stores only the aggregate's events. A load
rebuilds the aggregate by running its `@apply` handlers over those events. A
change that no event recorded was gone after the next load:

```python
account = repository.get(account_id)
account.balance = 99.0
repository.add(account)

repository.get(account_id).balance  # the balance before the assignment
```

The same code on a state-stored aggregate saves the new balance, so one domain
model behaved differently by storage. The guides told authors that business
methods only raise events. No check enforced that rule. Protean already
refused a few writes: a time field or a frozen field changed outside
`@apply`, an identifier change and an illegal status move.

## Decision

1. Protean raises `IncorrectUsageError` when code changes a field of a built
   event-sourced aggregate, or of one of its entities, outside an `@apply`
   handler of that aggregate. The rule covers assignment, deletion, an
   in-place change to a list, dict or set field, `model_copy(update=...)`,
   the `add_<field>()` and `remove_<field>()` methods, and a call that adds or
   removes a child through a `HasMany` list, such as `append()`. A child that an
   aggregate holds, or has removed, links only under a parent in that
   aggregate. An `@apply` handler that moves a child adds the new parent to
   the aggregate first. A handler that needs a child for another aggregate
   builds a new one from the event's data, so a replay can build it again.
2. The rule exempts the values passed to the constructor, Protean's own
   initialization, a load from the event store or a snapshot, and Protean's
   own link from a child to its parent. These paths build the aggregate from
   values Protean already holds. A `model_post_init` override that assigns a
   field after its call to `super().model_post_init(context)` raises.
3. Protean runs this check at the write, before the frozen-field and
   status-transition checks, so the field keeps its value. The error names
   the fix: raise an event and change the field in its `@apply` method. The
   refusal of a child from another aggregate runs inside the association
   write, and its error names both ways to fix the handler.
4. Protean raises with no configuration flag, under the silent-correctness
   exception of the breaking-change policy. The migration guide lists the
   change, and `protean check` reports each such write as
   `ES_STATE_CHANGED_OUTSIDE_APPLY`. A flag would let an application keep
   losing writes.

## Consequences

**Positive:**

- A field assignment, a deletion, an in-place change to a list, dict or set
  field, an `add_`/`remove_` call, or a call such as `append()` on a `HasMany`
  list reaches the event store as an event, or Protean raises at the write. The
  exception is an in-place change that writes the built-in type's storage
  directly, such as `set.add(board.labels, "x")` or a `heapq` function.
- Apart from in-place changes to containers Protean does not track, an
  event-sourced aggregate keeps every change it accepts, as a state-stored
  aggregate does.

**Negative:**

- Some methods set a field and then raise an event whose `@apply` handler sets
  the same field. Protean raises at that assignment, and the fix deletes it.
- Tests that set up an event-sourced aggregate by assignment fail. They have
  to raise events instead.
- An entity built on its own, outside any aggregate, raises on assignment
  too, because its class belongs to an event-sourced aggregate. Inside an
  `@apply` handler the assignment passes.
- Protean does not track some containers of an aggregate or an entity: a
  `ValueObjectList` field, and the nested containers that
  [ADR-0052](0052-track-in-place-changes-to-list-and-dict-fields.md) leaves
  out, such as an `OrderedDict` or a list inside a tuple. An in-place change to
  one of them, such as `append()`, skips the field's write path. A state-stored
  aggregate loses that change too, and this decision does not cover it.
- The rule does not cover the constructor. A load still loses a field that
  only the constructor sets.

## Alternatives Considered

- **Compare the aggregate's state with a replay of its events at
  `repository.add()`.** Rejected: change tracking cannot see the lost change.
  Every save would then read and replay the stream. A replay runs each `@apply`
  handler a second time, with any side effects. The comparison also flags
  child identifiers that the replay generates anew, which are not errors.
- **Warn for two minor releases, then raise.** Rejected: the writes stay lost
  during those releases, and a warning does not stop the loss.
