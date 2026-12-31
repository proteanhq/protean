---
table: fields
order: 260
---
**A dict passed to `from_dict` for a child entity gets dotted error keys**

The `ValidationError` that `from_dict` raises for the dict of a single child entity has the outer field name in each key, such as `child.code`.
An item of a child list keeps the plain key.
The constructor [refuses the dict](#a-constructor-refuses-a-dict-where-an-object-is-expected).
A value object field declared by its annotation adds no prefix, and neither does an invariant of the child entity.

---fix---

Read `e.messages["child.code"]` in place of `e.messages["code"]` for a single child entity.
For a value object, read the name of the field inside it, such as `e.messages["address"]`.
See [the keys of a nested error](../../reference/domain-elements/object-model.md#one-error-for-the-whole-tree).
