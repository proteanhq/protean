---
table: ir-and-schemas
order: 260
---
**JSON Schema accepts `null` in a collection that accepts `None`**

The new JSON Schema accepts `null` for an item or value of a collection such as <code>list[str &#124; None]</code>, and rejects one of another JSON type, such as a number.
For such a list or `dict`, 0.18 raised `AttributeError` on Python 3.11 to 3.13 when the annotation used <code>&#124; None</code>.
On Python 3.14 and later, or with `Optional[...]`, it wrote no item schema and accepted any type. 0.18 typed every set as a string, so its schema rejected every set payload.

---fix---

Register the new generated schemas with every registry and consumer that holds the old ones.
See [Optional fields](../../reference/cli/schema.md#optional-fields).
