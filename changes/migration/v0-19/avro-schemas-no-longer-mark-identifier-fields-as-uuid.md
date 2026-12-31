---
table: ir-and-schemas
order: 50
---
**Avro schemas no longer mark identifier fields as `uuid`**

A schema registry sees a changed type for each identifier that holds text, and Avro readers get a string.
The generated Avro type is a plain `string` with no `uuid` logical type.

---fix---

Re-register the schemas after you check the subject's compatibility mode.
Parse the string into a UUID where code needs one.
See [Scalar types](../../reference/cli/schema.md#scalar-types).
