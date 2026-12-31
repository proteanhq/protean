---
table: ir-and-schemas
order: 160
---
**Avro schemas type the values of a `dict` of scalars**

The Avro schema of a typed `dict` of scalar values changes from a map of `string` to a map of the value's type, such as `long` for `dict[str, int]`.
An Avro reader of a `dict[str, date]` gets a date in place of a string.

---fix---

Check the subject's compatibility mode first, because the new schema cannot read `date` values written with the old one.
Register the new generated schemas with every registry and consumer that holds the old ones.
See [Scalar types](../../reference/cli/schema.md#scalar-types).
