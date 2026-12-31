---
table: ir-and-schemas
order: 290
---
**The IR keeps the type of list choices**

`protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a field declares its choices as a list of values that are not all strings.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
See `choices` under [Field Attributes](../../reference/ir-specification.md#field-attributes).
