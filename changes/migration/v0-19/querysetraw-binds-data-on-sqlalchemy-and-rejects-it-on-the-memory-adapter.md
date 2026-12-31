---
table: persistence
order: 100
---
**`QuerySet.raw()` binds `data` on SQLAlchemy and rejects it on the memory adapter**

The SQLAlchemy adapter binds the `data` of `QuerySet.raw(query, data)` to the query's named placeholders.
The memory adapter raises `NotSupportedError` for non-empty `data`.
Both raise `IncorrectUsageError` when `data` is neither `None` nor a mapping.

---fix---

Pass `data` as a dict that maps placeholder names to values, or drop the argument.
On the memory adapter, drop a non-empty `data`.
