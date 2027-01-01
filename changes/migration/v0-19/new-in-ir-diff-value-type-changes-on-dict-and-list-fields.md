---
table: ir-and-schemas
order: 90
---
**New in `ir diff`: value type changes on `dict` and `list` fields**

`ir diff` reports adding, changing or removing the value type of a `dict`, `list` or `set` field as a breaking `field_type_changed`.
For a union, it compares every type, so <code>dict[str, int &#124; str]</code> changed to `dict[str, int]` breaks.
Against a 0.18 baseline, an unchanged union also reports `field_type_changed`, because 0.18 did not record the types of a union.
Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)) to clear the entry for an unchanged union.
Review each other reported value type change.
Rows stored while the field was untyped can fail to load once it is typed ([Dict and List value types](../../reference/compatibility/index.md#dict-and-list-value-types)).
