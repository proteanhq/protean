---
table: persistence
order: 500
---
**A child removed from one of two fields stays in the other**

When a loaded aggregate holds one child in two `HasMany(...)` or `HasOne(...)` fields through different links, a removal from one field [leaves the child in the other field](../../reference/fields/association-fields.md#customizing-foreign-keys-with-via).
In 0.18, `remove_<field>`, an assigned `[]` and an assigned `None` deleted the child from storage, or the save raised `ObjectNotFoundError`.
A `pop()` on the list saved nothing.
When the child declares the link as a field that is frozen or takes no `None`, the link keeps its value and the child loads in both fields again.

---fix---

To delete the child, remove it from each field that holds it.
