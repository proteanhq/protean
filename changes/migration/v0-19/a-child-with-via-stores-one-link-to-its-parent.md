---
table: persistence
order: 530
checklist: migrate-data
---
**A child with `via` stores one link to its parent**

A child that declares the `via` field of a `HasMany` or `HasOne`, such as `writer_uuid`, no longer gets the default link, such as `writer_id`, unless another field of the same parent links through that name.
A query that names the dropped field raises `KeyError`, `post.writer_id` raises `AttributeError`, `Post(writer_id=...)` raises `ValidationError`, and an `Index` or a rename that names it raises `IncorrectUsageError`.
When an annotated field sets `via`, a SQLAlchemy model that declares `writer_id = sa.Column(sa.String)` raises `IncorrectUsageError` too, unless the child has another field or attribute named `writer_id`.
When no other field of the parent holds the child, a parent assigned to `post.writer` or passed to `Post(writer=...)` writes `writer_uuid`.
See [Customizing Foreign Keys with `via`](../../reference/fields/association-fields.md#customizing-foreign-keys-with-via) for a parent with two such fields and for assigning `None`.

---fix---

Read and filter on the `via` field.
When an annotated field sets `via`, and the child has no other link and no field or attribute named `writer_id`, a query keeps [the default name](../../reference/fields/association-fields.md#link-name-in-a-query).
Remove the old field from indexes and database models.
To set the column type of the link, declare the `via` field on the database model.
On a SQL database, drop the old column from the child's table, as in `ALTER TABLE post DROP COLUMN writer_id`.
Keep the column when another field of the same parent links through it.
In that case, a stored row can hold the identifier in both columns and load in both fields.
Decide for each such row which field holds the child, because a child added through the `via` field and a child moved out of it look the same.
Set the default column to `NULL` when the `via` field holds the child.
Set the `via` column to `NULL` when the other field holds it.
A `via` field that takes no `None` refuses that value on load, so change its type to accept `None` first.
