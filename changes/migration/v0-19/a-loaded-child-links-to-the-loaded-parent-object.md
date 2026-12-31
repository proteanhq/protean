---
table: persistence
order: 510
---
**A loaded child links to the loaded parent object**

A child loaded with its aggregate holds the [loaded parent](../../reference/fields/association-fields.md#loaded-parent) in its parent field, so a change through `comment.post` changes `post`.
A child invariant that reads a parent field runs on load.

---fix---

Check code that changes a loaded child's parent link and expects the parent to stay as it was.
