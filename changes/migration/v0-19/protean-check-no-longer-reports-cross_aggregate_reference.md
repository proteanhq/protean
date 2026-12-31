---
table: cli
---
**`protean check` no longer reports `CROSS_AGGREGATE_REFERENCE`**

`protean check` reports no finding with this code, because a field annotation that names another aggregate raises `IncorrectUsageError`.
A suppression that names the code has no effect.

---fix---

Delete the code from `suppress_checks` and `[lint.suppressions]`.
Hold the other aggregate's identifier in the field, such as `customer_id: str`.
