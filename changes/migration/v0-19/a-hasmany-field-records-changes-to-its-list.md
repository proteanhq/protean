---
table: domain-model
order: 150
---
**A child list field records changes to its list**

Assigning a list to a `list[X]` field of child entities replaces the children, where 0.18 added to them.
`append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` change the stored children and run the invariants, where 0.18 saved nothing.
`insert`, `sort`, `reverse`, `*=` and an assignment to an index or a slice raise `NotSupportedError`.
Adding a child that the list holds, or its identity in another object, raises `IncorrectUsageError`.
In a replay, code that reads a list named in `reserved` raises `AttributeError`, and `hasattr(self, "items")` is true.

---fix---

To keep the current children, call `append` or `extend` in place of the assignment.
Replace `insert` and `items[i] = x` with `append`, after a `remove` where the new child takes the place of an old one.
Replace `sort` and `reverse` with `sorted(order.items, key=...)` where you read the list.
Change a current child in place, and do not assign a copy of it.
To edit a list without changing the aggregate, copy it with `list(order.items)`.
Loop over `list(order.items)` when the loop adds or removes children, because a loop over `order.items` skips children and raises no error.
In an `@apply` method of an old event, delete a guard such as `getattr(self, "items", None) or []` or `hasattr(self, "items")`, and delete the code that reads the removed list.
The [list operations reference](../../reference/fields/association-fields.md#list-operations) lists each call, and the [compatibility reference](../../reference/compatibility/index.md#evolution-aware-classification) describes `reserved` in a replay.
