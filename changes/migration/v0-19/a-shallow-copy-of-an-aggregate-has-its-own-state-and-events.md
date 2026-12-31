---
table: persistence
order: 630
---
**A shallow copy of an aggregate has its own state and events**

On a copy from `copy.copy(order)` or `order.model_copy()`, a write that breaks an invariant raises `ValidationError`.
A write to a simple field, an event raised or a list call on the copy no longer reaches `order`.
The copy [shares the child entities](../../reference/domain-elements/object-model.md#shallow-copy-of-an-aggregate) of `order`, and adding one to the copy raises `IncorrectUsageError`.
Removing one from the copy can clear its link to `order`, and the next save of `order` stores that.

---fix---

Change `order` itself, and raise its events on it, where the code relied on the copy to do so.
Use `copy.deepcopy(order)` when the code changes children, removes them, or raises events through them on the copy.
Wrap a series of writes to the fields of the copy that passes only as a whole in `atomic_change(copy)`.
