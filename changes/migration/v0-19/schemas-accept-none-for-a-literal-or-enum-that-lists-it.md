---
table: ir-and-schemas
---
**Schemas accept `None` for a `Literal` or an Enum that lists it**

JSON Schema and Avro give a `null` branch to a field typed by a `Literal` that lists `None`, such as `Literal["a", None]`, or by an Enum with a `None` value, and to the items or values of a list, set or `dict` of either.
`protean schema generate --format protobuf` and `--format all` raise `ValueError` for such a list, set or `dict`.
When `None` comes first and the other values are integers, as in `Literal[None, 3]`, a field that 0.18 wrote as a string is an integer in all three formats.
In Avro, the items or values of a list, set or `dict` of integers and `None` change from `string` to `["null", "long"]`.
Against a 0.18 baseline, `protean ir diff` reports a breaking `field_type_changed` for each field whose type changed and for each such list, set or `dict`.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Update each consumer that reads a changed field, item or value as a string to read an integer or `null`.
Register the new generated schemas with every registry and consumer that holds the old ones.
To generate Protobuf schemas, remove `None` from the item or value type.
See [Optional fields](../../reference/cli/schema.md#optional-fields).
