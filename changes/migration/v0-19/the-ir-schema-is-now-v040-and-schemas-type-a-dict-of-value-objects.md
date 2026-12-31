---
table: ir-and-schemas
order: 130
---
**The IR schema is now v0.4.0, and schemas type a `dict` of value objects**

`protean ir check` reports a version mismatch and exits 3, and the `protean-check-staleness` hook fails.
`protean schema generate` types a `dict` of value objects as a map of that value object.
In Protobuf, a value object whose name ends in `Entry` can be written under another name.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Register the new generated schemas with every registry and consumer that holds the old ones.
See [Nested structures](../../reference/cli/schema.md#nested-structures) and [Protobuf names that end in `Entry`](../../reference/cli/schema.md#protobuf-names-that-end-in-entry).
