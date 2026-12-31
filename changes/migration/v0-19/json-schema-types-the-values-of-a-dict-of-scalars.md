---
table: ir-and-schemas
order: 170
---
**JSON Schema types the values of a `dict` of scalars**

A consumer that validates with the new schema rejects a value of another JSON type in a typed `dict` of scalar values, such as `"x"` or `"1"` in a `dict[str, int]`.
The 0.18 schema accepted a value of any type.
When a list or set field from a Pydantic model outside Protean holds a union, the new item schema accepts each type of the union.
For <code>Union[int, str]</code>, 0.18 wrote a list with no item type, and wrote a set as a `string`.

---fix---

Register the new generated schemas with every registry and consumer that holds the old ones.
See [Nested structures](../../reference/cli/schema.md#nested-structures) and [Scalar types](../../reference/cli/schema.md#scalar-types).
