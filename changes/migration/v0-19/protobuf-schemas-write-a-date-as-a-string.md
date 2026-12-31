---
table: ir-and-schemas
order: 190
---
**Protobuf schemas write a `date` as a `string`**

The Protobuf type of a `date` field and a `list[date]` item changes from `google.protobuf.Timestamp` to `string`, and a reader gets an ISO 8601 string.
A JSON payload with a date such as `2026-01-01` did not parse against the 0.18 schema.
A `dict[str, datetime]` changes from `map<string, string>` to a map of Timestamp.

---fix---

Register the new generated schemas with every registry and consumer that holds the old ones.
If you exchange binary Protobuf data, update producers and consumers together, because the two types have different binary encodings.
Read stored binary data with the old schema and write it again with the new one.
Under the new schema, a stored `date` raises a decode error, except that 1970-01-01 reads as an empty string.
Parse the string where a consumer needs a `date`.
See [Scalar types](../../reference/cli/schema.md#scalar-types).
