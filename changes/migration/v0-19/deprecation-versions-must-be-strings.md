---
table: ir-and-schemas
order: 60
---
**Deprecation versions must be strings**

`deprecated=` on an element, a field or a `FieldSpec` raises `ConfigurationError` when `since` or `removal` is a number.
`diff_ir()` raises it on a malformed `deprecated` block in either IR, and `protean ir diff` exits 2.

---fix---

Quote every `since` and `removal` version, such as `"0.20"`.
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
See [Deprecation lifecycle](../../reference/compatibility/index.md#deprecation-lifecycle).
