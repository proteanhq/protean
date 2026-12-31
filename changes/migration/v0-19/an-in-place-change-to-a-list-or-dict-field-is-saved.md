---
table: persistence
order: 590
---
**An in-place change to a `list` or `dict` field is saved**

On an aggregate or entity, an [in-place change](../../reference/fields/container-fields.md#in-place-changes) such as `order.tags.append("rush")` is stored by the next save, and raises `ValidationError` when it breaks a field rule or an invariant.
An invariant that makes such a change on every run hits Python's recursion limit.
`type(order.tags) is list` returns `False`.

---fix---

Wrap a series of changes that passes only as a whole in `atomic_change`.
Move an in-place change out of an invariant into the method that changes the aggregate.
Use `isinstance()` in place of `type(...) is list` or `type(...) is dict` checks on these fields.
