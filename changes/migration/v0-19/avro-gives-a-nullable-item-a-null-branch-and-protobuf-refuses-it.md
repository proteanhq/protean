---
table: ir-and-schemas
order: 270
---
**Avro gives a nullable item a `null` branch, and Protobuf refuses it**

The Avro schema of a collection such as <code>list[str &#124; None]</code> accepts a `None` item, which no 0.18 Avro schema did.
`protean schema generate --format protobuf` and `--format all` raise `ValueError` for such a field, and the message names the element and the field.

---fix---

Register the new generated schemas with every registry and consumer that holds the old ones.
To generate Protobuf schemas, remove <code>&#124; None</code> from the item type.
See [Optional fields](../../reference/cli/schema.md#optional-fields), and [`protean schema generate`](../../reference/cli/schema.md#protean-schema-generate) for the files that a failed run leaves.
