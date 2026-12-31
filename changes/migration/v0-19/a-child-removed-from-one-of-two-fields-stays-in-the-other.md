---
table: persistence
order: 500
---
**A child links to one field of its parent**

Loading an aggregate raises `ValidationError` when both links of a stored child hold its identifier, because [one field of a parent holds a child](../../reference/fields/association-fields.md#customizing-foreign-keys-with-via).
In 0.18, two `HasMany(...)` or `HasOne(...)` fields could hold one child.

---fix---

In each such row, set the link of one field to `NULL`, as described for [a child with `via`](#a-child-with-via-stores-one-link-to-its-parent).
