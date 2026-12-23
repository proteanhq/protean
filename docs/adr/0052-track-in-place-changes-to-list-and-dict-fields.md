# ADR-0052: Track in-place changes to list and dict fields

**Status:** Accepted

**Date:** December 2026

## Context

Before this decision, a `List` or `Dict` field held a built-in `list` or
`dict`. A call that changed the value in place, such as
`order.tags.append("rush")` or `customer.prefs["email"]["daily"] = True`,
changed the value and ran no check. The entity stayed unchanged.

- A save of a loaded aggregate with no other change skipped the entity, so the
  store kept the old value and raised no error.
- The call ran no field rule and no invariant, so it could put a value on the
  entity that an assignment would refuse.
- The docs told the reader to assign a new list or dict, and nothing checked
  that code followed that advice.

A field of free-form JSON, such as `dict[str, Any]`, holds lists and dicts
nested at any depth. A change to a nested value had the same faults.

## Decision

1. An in-place change to a `List` or `Dict` field is an assignment to the
   field. The field holds a `list` or `dict` subclass bound to its entity and
   field. The subclass behaves as the built-in type for `isinstance`,
   iteration, comparison and serialization, and stays out of the public API.
   Authors follow one rule for every way to change a field.
2. Each in-place call is one change, checked as an assignment. It runs the
   field's type, limits, choices and validators, the `frozen` flag and the
   entity's invariants. When a check fails, the call raises what the
   assignment raises and the container keeps its value from before the call.
   The error appears on the line that made the change. Inside an
   `atomic_change` block, Protean runs the invariants when the block exits.
   `tags += [...]` is one change, checked once.
3. Protean tracks the methods that change the container. On a list these are
   `append`, `extend`, `insert`, `remove`, `pop`, `clear`, `sort`, `reverse`,
   `+=`, `*=`, and setting or deleting an index or a slice. On a dict these are
   setting or deleting a key, `update`, `setdefault`, `pop`, `popitem`, `clear`
   and `|=`. A function that calls one of these methods, such as
   `bisect.insort` or `random.shuffle`, is tracked too. A function that writes
   the built-in list's storage directly bypasses tracking: the `heapq`
   functions, and calling `__init__` on the field's value. Such a call does
   not mark the entity changed. An assignment of the field afterwards marks
   it.
4. Protean tracks the lists and dicts nested at every depth of the field's
   value, inside other lists and dicts. Protean checks a change to a nested
   value as an assignment to the field that holds it. Free-form JSON holds
   nested values, and with top-level tracking alone their changes would be
   lost. A subclass of `list` or `dict` nested in the value, such as an
   `OrderedDict` inside an untyped `List()` field, keeps its type, and Protean
   does not track its changes. The same holds for a list or dict inside a
   tuple.
5. A list or dict that the field no longer holds is a plain value. This covers
   the old value after an assignment, an item removed from the field's value,
   and a copy. Protean does not mark the entity changed when it changes.
   Protean copies a list assigned from another entity's field, so two entities
   never share a container.
6. The change ships with no setting and no deprecation period. A call that
   breaks a rule raises in the next minor release, with a migration entry.
   ADR-0004 allows this under "Exception: Silent Correctness Bug": the old
   behaviour accepted a value the entity's own checks refuse, and behaviour
   that accepts invalid state always falls under that exception.

## Consequences

**Positive:**

- `order.tags.append("rush")` followed by a save stores the change.
- An in-place change that breaks a field rule or an invariant raises on the
  line that made it.
- A caller that holds a list or dict the field still holds sees every later
  change, also after a call that raised.

**Negative:**

- Each in-place call copies the field's value and runs the field's checks and
  the entity's invariants. A loop of many calls on a large value costs more
  than the same loop on a built-in list. `atomic_change` defers only the
  invariants.
- An in-place call that breaks a rule now raises.
- An invariant that changes a list or dict field in place runs the invariants
  again, as an assignment inside an invariant does.
- Tracking covers the `List` and `Dict` fields of entities and aggregates. An
  in-place change to a `set` field of an aggregate or an entity, or to a list,
  dict or set field of a projection, does not mark the element changed. A save
  can lose the change. A list, dict or set field of a value object, an event, a
  command or a query refuses an in-place change with `IncorrectUsageError`.

## Alternatives Considered

- **Refuse an in-place change with an error.** Rejected: ADR-0050, decision 8,
  decides that a list of child entities records its own changes. With a
  refusal, `order.items.append(...)` would work and `order.tags.append(...)`
  would raise.
- **Compare each field with its loaded value at save.** Rejected: a broken
  rule would raise at the save, away from the line that caused it.
