---
table: ir-and-schemas
order: 240
---
**Value objects outside every cluster get an IR section and schema files**

The committed `.protean/ir.json` is stale, because the IR gains a top-level `value_objects` section.
The Protobuf full name of each such value object changes from `<holder-package>.<Holder>.<Name>` to `<vo-package>.<Name>`.
`protean check` reports `DEPRECATED_ELEMENT` for one marked deprecated.
Two with one class name make `protean schema generate` fail with `ValueError: Several elements map to the same schema file`.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Run `protean schema generate` and register the new schemas with every registry and consumer that holds the old ones.
Rename one of two such value objects that share a class name.
See [Unplaced Value Objects](../../reference/ir-specification.md#unplaced-value-objects).
