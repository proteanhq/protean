---
table: ir-and-schemas
order: 90
---
**New in `ir diff`: value type changes on `dict` and `list` fields**

`ir diff` reports adding, changing or removing the value type of a `dict` or `list` field as a breaking `field_type_changed`.
Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.

---fix---

Review each reported value type change.
Rows stored while the field was untyped can fail to load once it is typed ([Dict and List value types](../../reference/compatibility/index.md#dict-and-list-value-types)).
