---
table: fields
order: 230
---
**A child's parent field raises for an object of the wrong class**

Assigning or passing an object of another class to a child's parent field, such as `comment.post`, raises `ValidationError` keyed `_entity`.
An [empty value](../../reference/fields/association-fields.md#reference) passes.

---fix---

Assign an instance of the target class, or set the shadow attribute, such as `post_id`, to its identifier.
Catch `ValidationError` in place of `AssertionError`.
