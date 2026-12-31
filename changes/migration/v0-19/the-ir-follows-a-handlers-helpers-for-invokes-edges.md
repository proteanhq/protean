---
table: ir-and-schemas
order: 300
---
**The IR follows a handler's helpers for `invokes` edges**

`protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a handler calls an aggregate method through a module-level function or a private method called on `self`.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
See [Method Edges](../../reference/ir-specification.md#method-edges).
