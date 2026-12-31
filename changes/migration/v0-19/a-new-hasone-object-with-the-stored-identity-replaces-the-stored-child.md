---
table: domain-model
order: 220
---
**A new object with the stored identity replaces the stored child in a single child field**

Assigning a new object such as `Note(id=order.note.id, text="n2")` to a single child field, directly or after `None`, stores the new object's values and deletes the entities enclosed in the stored child.
The save raises `ValidationError` when an invariant fails without them.
In 0.18, a direct assignment dropped the new values of the plain fields without an error, and one after `None` raised `ValidationError` on save.

---fix---

To keep the enclosed entities, change the fields of the stored child in place, as in `order.note.text = "n2"`.
You can also assign the new object first, and then call `clear()` on its child list and `extend()` with those entities, or assign them to its single child fields.
`append` with no `clear()` before it raises `IncorrectUsageError` for one of their identities.
See [Removed and replaced children](../../reference/fields/association-fields.md#removed-and-replaced-children).
