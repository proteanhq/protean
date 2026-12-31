---
table: ir-and-schemas
order: 150
---
**Generated schemas accept `None` for a required field that accepts it**

`protean schema generate` gives a required field that accepts `None` a `null` branch in JSON Schema and Avro.
In Protobuf, the field gets the `optional` label, unless it is a list, set or `dict`.
An Avro reader that resolves new data to the old schema fails on each record where the field holds `None`.
A field that refuses `None` and is not required, such as `count: int = 0`, loses the `null` branch and label that 0.18 gave it.
So the new schemas refuse `null` there, and a reader on the new Avro schema fails on old data that holds it.
Avro defaults change too, because 0.18 wrote `null` in place of a static default such as `0`.
Against an older baseline, `protean ir diff` can give an unchanged field the Avro verdict `FORWARD` or a breaking `field_made_non_nullable`.
From an element of an older IR, `generate_element_schema`, `generate_avro_schema` and `generate_proto_schema` give an optional field no `null` branch.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)) before you run `protean schema generate --ir`, because an IR file from 0.18 does not record which fields accept `None`.
If you pass an element from an older IR to one of the three single-element functions, take the element from the regenerated IR, or pass the whole IR to `generate_schemas`, `generate_avro_schemas` or `write_schemas`.
Update each consumer to the new schema before a producer writes with it.
Register the new generated schemas with every registry and consumer that holds the old ones.
See [Optional fields](../../reference/cli/schema.md#optional-fields) for the types and defaults, and [`protean ir diff`](../../reference/cli/ir.md#protean-ir-diff) for the Avro verdicts.
