---
table: domain-model
order: 140
---
**A child leaves the link to its parent to the parent's field**

A child held by an annotated field, such as `comments: list[Comment]`, raises `IncorrectUsageError` when it declares a `Reference` to its parent, or another field under the parent's name.
The parent's class statement raises it.
When the annotation holds a name that does not resolve yet, `domain.init()` raises it.

---fix---

Annotate the parent's field, and delete the `Reference` from the child.
To keep the name of its link, set `via` on the parent's field.
Rename a field of another kind that uses the parent's name.
See [Link to the parent](../../reference/fields/association-fields.md#link-to-the-parent).
