---
table: ir-and-schemas
order: 310
---
**The IR records the stored names of a database model**

`protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when the domain has a database model, or a child entity whose parent link Protean adds.
The IR gains the keys `element`, `stored_names` and `links`.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
See [Other Cluster Elements](../../reference/ir-specification.md#other-cluster-elements), [Projections & Read Side](../../reference/ir-specification.md#projections-read-side) for the model of a projection, and `links` under [Field Attributes](../../reference/ir-specification.md#field-attributes).
