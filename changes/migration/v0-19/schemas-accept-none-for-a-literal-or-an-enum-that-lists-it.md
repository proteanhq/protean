---
table: ir-and-schemas
---
**Schemas accept `None` for a `Literal` or an Enum that lists it**

JSON Schema and Avro give a `null` branch to a field typed by a `Literal` that lists `None`, such as `Literal["a", None]`, or by an Enum with a `None` value, and to the items or values of a list, set or `dict` of either.
`protean schema generate --format protobuf` and `--format all` raise `ValueError` for such a list, set or `dict`.
0.18 wrote a field as a string when its type was a `Literal` with `None` first or an Enum with a `None` value.
When the other values have one type, all three formats now write that type: an integer for `Literal[None, 3]`, and a float for `Literal[None, 1.5]`.
In Avro, the items of a list and the values of a `dict` change from `string` to `["null", <type>]`, such as `["null", "long"]` for integers.
0.18 wrote a set of either as a string, and JSON Schema and Avro now write an array.
Against a 0.18 baseline, `protean ir diff` reports a breaking `field_type_changed` for each field whose type changed and for each such list, set or `dict`.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Update each consumer that reads a changed field, item or value as a string to read its new type or `null`.
Register the new generated schemas with every registry and consumer that holds the old ones.
To generate Protobuf schemas, remove `None` from the item or value type.
See [Optional fields](../../reference/cli/schema.md#optional-fields).
