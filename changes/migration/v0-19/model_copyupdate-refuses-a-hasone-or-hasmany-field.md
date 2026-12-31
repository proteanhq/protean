---
table: persistence
order: 650
---
**`model_copy(update=...)` refuses a `HasOne` or `HasMany` field**

`order.model_copy(update={"lines": [...]})` raises `IncorrectUsageError` when `lines` is a child entity field, for a shallow and a deep copy of an aggregate or entity.
In 0.18, the copy kept the old children.
An `@apply` method raises it too, also on replay, so an event stream that loads in 0.18 can fail to load.

---fix---

Remove the field name from `update`.
Then assign the field on the copy, as in `copied.lines = [...]`, or call `copied.lines.append(new_line)`.
To keep or change existing children on the copy of an aggregate that is not event-sourced, use `copy.deepcopy(order)` and build the list from its children, as in `copied.lines = [*copied.lines, new_line]`.
Pass the children of a `frozen` field when you construct the object.
In an `@apply` method, change the children on `self`, or give new children to a shallow copy of an entity that the aggregate holds.
Outside an `@apply` method of an event-sourced aggregate, raise an event and change the children in its `@apply` method.
[Copies with `update`](../../reference/domain-elements/object-model.md#copies-with-update) lists the copies that refuse a change.
