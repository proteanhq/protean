# ADR-0052: Track in-place changes to list, dict and set fields

**Status:** Accepted

**Date:** December 2026

## Context

Before this decision, a list, dict or set field held a built-in `list`, `dict`
or `set`. A call that changed the value in place, such as
`order.tags.append("rush")` or `customer.prefs["email"]["daily"] = True`,
changed the value and ran no check. The entity stayed unchanged.

- A save of a loaded aggregate with no other change skipped the entity, so the
  store kept the old value and raised no error.
- A save of a loaded projection lost the change in the same way.
- The call ran no field rule and no invariant, so it could put a value on the
  entity that an assignment would refuse.
- The docs told the reader to assign a new value, and nothing checked that code
  followed that advice.

A field of free-form JSON, such as `dict[str, Any]`, holds lists and dicts
nested at any depth. A change to a nested value had the same faults.

## Decision

1. An in-place change to a list, dict or set field of an aggregate, an entity
   or a projection is an assignment to the field. The field holds a `list`,
   `dict` or `set` subclass bound to its element and field. The subclass
   behaves as the built-in type for `isinstance`, iteration, comparison and
   serialization, and stays out of the public API. Authors follow one rule for
   every way to change a field.
2. Each in-place call is one change, checked as an assignment. It runs the
   field's type, limits, choices and validators, and the `frozen` flag. On an
   aggregate, or an entity that an aggregate holds, it also runs the invariants.
   A projection has no invariants. When a check fails, the call raises what the
   assignment raises and the container keeps its value from before the call. The error appears on
   the line that made the change. Inside an `atomic_change` block, Protean runs
   the invariants when the block exits. `tags += [...]` is one change, checked
   once. `setdefault` with a key the dict already holds is the exception: it
   returns the stored value, changes nothing and runs no check.
3. Protean tracks the methods that change the container. On a list these are
   `append`, `extend`, `insert`, `remove`, `pop`, `clear`, `sort`, `reverse`,
   `+=`, `*=`, and setting or deleting an index or a slice. On a dict these are
   setting or deleting a key, `update`, `setdefault`, `pop`, `popitem`, `clear`
   and `|=`. On a set these are `add`, `remove`, `discard`, `pop`, `clear`,
   `update`, `difference_update`, `intersection_update`,
   `symmetric_difference_update`, `|=`, `&=`, `-=` and `^=`. A function that
   calls one of these methods, such as `bisect.insort` or `random.shuffle`, is
   tracked too. A function that writes the built-in type's storage directly
   bypasses tracking: the `heapq` functions, calling `__init__` on the
   field's value, and a call through the built-in class, such as
   `set.add(order.labels, "rush")`. Such a call does not mark the element
   changed. An assignment of the field afterwards marks it.
4. Protean tracks the lists, dicts and sets nested at every depth of the
   field's value, inside other lists and dicts. Protean checks a change to a
   nested value as an assignment to the field that holds it. Free-form JSON
   holds nested values, and with top-level tracking alone their changes would
   be lost. A subclass of `list`, `dict` or `set` nested in the value, such as
   an `OrderedDict` inside an untyped `List()` field, keeps its type, and
   Protean does not track its changes. The same holds for a list, dict or set
   inside a tuple. A save stores an `OrderedDict` as JSON, so a load returns a
   dict that Protean tracks.
5. A list, dict or set that the field no longer holds is a plain value. This
   covers the old value after an assignment, an item removed from the field's
   value, and a copy. Protean does not mark the element changed when it
   changes. Protean copies a value assigned from another element's field, so
   two aggregates, entities or projections share no tracked container. They do
   share the containers that decision 4 leaves untracked, such as an
   `OrderedDict` or a list inside a tuple.
6. The change ships with no setting and no deprecation period. A call that
   breaks a rule raises in the next minor release, with a migration entry.
   ADR-0004 allows this under "Exception: Silent Correctness Bug": the old
   behaviour accepted a value the element's own checks refuse, and behaviour
   that accepts invalid state always falls under that exception.

## Consequences

**Positive:**

- `order.tags.append("rush")` followed by a save stores the change.
- An in-place change that breaks a field rule or an invariant raises on the
  line that made it.
- A caller that holds a list, dict or set the field still holds sees every
  later change, also after a call that raised.

**Negative:**

- Each in-place call copies the field's value and runs the field's checks, and
  on an aggregate or an entity the invariants. A call that leaves the value
  equal, such as `add()` of an item the set holds, costs the same. `setdefault`
  with a key the dict holds copies nothing and runs no check. A loop of
  many such calls on a large value costs more than the same loop on a built-in
  list. `atomic_change` defers only the invariants.
- An in-place call that breaks a rule now raises.
- An invariant that changes a list, dict or set field in place runs the
  invariants again, as an assignment inside an invariant does.
- An invariant or a validator can change another field's list, dict or set in
  place and then refuse the value. The change to the other field stays, and it
  does not mark the element changed.
- The outer list, dict or set of a process manager field is a plain one. An
  in-place change to it runs no check. A process manager stores its field values
  in the event of each handler run, so the change is saved. The exception is a
  stored value that breaks a rule of its field, such as a list longer than
  `max_length`. A load keeps that value read-only, and an in-place change to it
  raises `IncorrectUsageError`.
- A list or dict nested under `Any` in a process manager field keeps the
  behaviour of its source. One that a load rebuilt from the stored event refuses
  an in-place change with `IncorrectUsageError`. One assigned from the field of
  an aggregate, an entity or a projection still belongs to that field, so a
  change to it runs the checks of that element and marks it changed.
- A list, dict or set field of a value object, an event, a command or a query
  refuses an in-place change with `IncorrectUsageError`.

## Alternatives Considered

- **Refuse an in-place change with an error.** Rejected: ADR-0050, decision 8,
  decides that a list of child entities records its own changes. With a
  refusal, `order.items.append(...)` would work and `order.tags.append(...)`
  would raise.
- **Compare each field with its loaded value at save.** Rejected: a broken
  rule would raise at the save, away from the line that caused it.
