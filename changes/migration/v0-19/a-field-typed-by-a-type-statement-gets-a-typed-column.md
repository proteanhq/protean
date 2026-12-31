---
table: persistence
order: 660
---
**A field typed by a `type` statement gets a typed column**

In 0.18, a field whose type is a [`type` statement](../../reference/fields/defining-fields.md#shared-field-types), such as <code>starts_at: Moment &#124; None</code> with `type Moment = datetime`, had a text column.
It gets the column of the statement's value, a value object gets one column for each of its fields, and the Elasticsearch mapping changes the same way.
An existing table or index stays as it is.
`IncorrectUsageError` is raised for a `type` statement that comes after the Pydantic model whose field an element inherits, and for a plain mixin's field with a `type` statement and no `field()`.

---fix---

Stop the application and [convert each such column](#convert-the-column-of-a-field-typed-by-a-type-statement) before you start it on 0.19.
Move the `type` statement of a Pydantic model above the model.
Declare the mixin's field on the element class, or give it a `field()` on the mixin.
