---
table: persistence
order: 600
---
**An in-place change to a set field or to a projection field is saved**

An [in-place change](../../reference/fields/container-fields.md#in-place-changes) to a `set` field of an aggregate or entity, or to a list, dict or set field of a projection, is stored by the next save.
It raises `ValidationError` when it breaks a field rule, a `frozen` flag or an invariant.
A call that leaves the value equal, such as `add()` of an item the set holds, also marks the element changed, and a frozen field refuses it.
The exception is `setdefault()` with a key the dict holds.
A `set` change outside an `@apply` method of an event-sourced aggregate raises `IncorrectUsageError`.
An invariant that makes such a change on every run hits Python's recursion limit.
`type(order.labels) is set` returns `False`.
A changed copy of a projection no longer marks the original changed.

---fix---

On an aggregate or entity, wrap a series of changes that passes only as a whole in `atomic_change`.
On a projection, build the final value and assign it once.
Move an in-place change out of an invariant into the method that changes the aggregate.
On an event-sourced aggregate, raise an event and change the set in its `@apply` method.
Use `isinstance()` in place of `type(...) is set`, `type(...) is list` or `type(...) is dict` checks on these fields.
