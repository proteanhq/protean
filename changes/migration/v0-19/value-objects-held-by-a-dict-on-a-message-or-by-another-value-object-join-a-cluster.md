---
table: ir-and-schemas
order: 230
---
**Value objects held by a `dict` on a message or by another value object join a cluster**

`protean ir diff` reports a breaking `field_type_changed` for a value object's own field that holds one value object, and a breaking `element_removed` for a value object that declares `part_of` and that another aggregate's field holds.
Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.
`write_schemas` moves that value object's files to the `part_of` aggregate's folder, and Protobuf files import the new path.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Register the new generated schemas with every registry and consumer that holds the old ones.
Rename one of two same-named value objects that land in one cluster, because `write_schemas` raises `ValueError: Several elements map to the same schema file` for them.
See [Value Objects Across Aggregates](../../reference/ir-specification.md#value-objects-across-aggregates).
