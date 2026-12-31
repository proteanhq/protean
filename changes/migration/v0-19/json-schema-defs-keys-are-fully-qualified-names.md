---
table: ir-and-schemas
order: 250
---
**JSON Schema `$defs` keys are fully qualified names**

Code that looks up a `$defs` entry by class name in the JSON Schema from `protean schema show` or `generate_schemas()` does not find it.
Each key is a fully qualified name, such as `billing.Address`.

---fix---

Look up `$defs` entries by fully qualified name ([Nested structures](../../reference/cli/schema.md#nested-structures)).
Regenerate committed schemas with `protean schema generate` and register them with every registry that holds the old ones.
