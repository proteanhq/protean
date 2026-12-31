---
table: persistence
order: 640
---
**A shallow copy of a child entity belongs to no aggregate**

On a copy from `copy.copy(item)` or `item.model_copy()`, an assignment runs the invariants of the item and [skips those of the aggregate](../../reference/domain-elements/object-model.md#shallow-copy-of-a-child-entity).
`atomic_change(order)` does not defer them, and `self._owner` is `None`, so an invariant that reads `self._owner.status` raises `AttributeError`.
An `@apply` method that assigns fields of a copy one at a time raises `ValidationError` when a value in between breaks an invariant, also on replay, so an event stream that loads in 0.18 can fail to load.
`raise_()` on the copy raises `ConfigurationError`.
Adding a child of `item` to the copy raises `IncorrectUsageError`.

---fix---

Change `item` itself where the code relied on the invariants of `order`.
In an `@apply` method, assign the fields on `item`, or pass values that are valid only together in one call, such as `item.model_copy(update={"low": 10, "high": 20})`.
Raise the event on `item` or on `order`.
When `order` is not event-sourced, use `copy.deepcopy(item)` for a copy whose children the code changes.
That copy belongs to a copied aggregate.
