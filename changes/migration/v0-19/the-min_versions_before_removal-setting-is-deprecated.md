---
table: ir-and-schemas
order: 40
---
**The `min_versions_before_removal` setting is deprecated**

Loading a `.protean/config.toml` that sets `min_versions_before_removal` under `[compatibility.deprecation]` emits `RemovedInProtean021Warning`.
The setting never had an effect.
`CompatConfig(min_versions_before_removal=...)` raises `TypeError`, and reading the attribute raises `AttributeError`.

---fix---

Delete the key from `.protean/config.toml` and the argument from `CompatConfig()` calls.
Set `removal` in `deprecated={...}` to the version in which the removal is due ([Deprecation lifecycle](../../reference/compatibility/index.md#deprecation-lifecycle)).
