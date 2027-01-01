---
table: domain-model
order: 230
---
**A new object with a removed child's identity replaces the stored child in a child list**

Removing a stored child from a child list field and adding a new object with its identity, such as `Line(id=line.id, name="new")`, deletes the entities enclosed in the stored child and stores the ones you gave the new object.
When the new object goes into the same field of the same parent object, the save raises `ValidationError` if an invariant fails without the deleted entities.
The save also discards your edits to the entities that such a new object loaded from storage.
In 0.18, the save kept the enclosed entities.
It dropped an entity with a stored identity that you gave the new object, or raised `ValidationError`.

---fix---

To keep the enclosed entities and your edits to them, change the fields of the stored child in place.
You can also add the new object first, and then call `clear()` on its child list and `extend()` with those entities, or assign them to its single child fields.
`append` with no `clear()` before it raises `IncorrectUsageError` for one of their identities.
See [Removed and replaced children](../../reference/fields/association-fields.md#removed-and-replaced-children).
