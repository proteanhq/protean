---
table: fields
order: 130
---
**A field annotation outside the legal list raises**

A field annotation outside the legal field types, such as `dict`, `Any`, `tuple[int, int]`, <code>int &#124; str</code> or `Annotated[int, Field(...)]`, raises `IncorrectUsageError` when Python creates the class.

---fix---

Change each refused annotation to a [legal field type](../../reference/fields/defining-fields.md#legal-field-types).
Move a Pydantic bound to the matching keyword, as in `field(min_value=1)`.
Regenerate a scaffold that holds `Annotated[str, Field(max_length=N)]`.
