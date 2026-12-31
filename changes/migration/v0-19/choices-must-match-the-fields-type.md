---
table: fields
order: 20
---
**Choices must match the field's type**

A field whose choices mix types, include `None`, or hold a subclass of the field's type raises `IncorrectUsageError` when Protean creates the class.
`choices` on a `list` or a `dict` field raises too.

---fix---

Give each choice the field's type, as in `rate: float = field(choices=[1.0, 0.5])`.
Leave out `None`.
For an Enum over integer values, annotate the field with the Enum.
See [`choices`](../../reference/fields/arguments.md#choices).
