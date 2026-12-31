---
table: persistence
order: 150
---
**Provider capability helpers removed**

`has_capability`, `has_all_capabilities` and `has_any_capability` are gone from providers, and Protean calls no override of them.
A built-in provider's `capabilities` holds extra flags, so `==` against a convenience set such as `DatabaseCapabilities.IN_MEMORY` is false.

---fix---

[Test flags](../../reference/adapters/database/index.md#checking-capabilities-at-runtime) with `in` for all of a set and `&` for any of a set, as in `DatabaseCapabilities.RAW_QUERIES in provider.capabilities`.
