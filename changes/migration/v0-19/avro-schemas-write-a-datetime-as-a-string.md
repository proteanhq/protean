---
table: ir-and-schemas
order: 180
---
**Avro schemas write a `datetime` as a `string`**

The Avro type of a `datetime` field and a `list[datetime]` item changes from a `timestamp-millis` `long` to a `string`, and an Avro reader gets an ISO 8601 string.
The 0.18 schema refused a `to_dict()` payload that held a `datetime` value in one of those fields.

---fix---

Check the subject's compatibility mode first, because neither schema reads `datetime` values written with the other.
Register the new generated schemas with every registry and consumer that holds the old ones.
Parse the string where a consumer needs a `datetime`.
See [Scalar types](../../reference/cli/schema.md#scalar-types).
