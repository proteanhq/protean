---
table: domain-model
order: 190
---
**A child moved to an occupied single child field replaces the child there**

Moving a stored child to a single child field that holds another child, such as <code>badge: Badge &#124; None</code>, stores the moved child.
The save deletes the replaced child and the entities enclosed in it.
In 0.18, the save deleted the moved child without an error or raised `ObjectNotFoundError`, depending on the order of the two fields in the class.

---fix---

Remove code that worked around the lost child or the error, such as a second save that adds the child again, or an `except ObjectNotFoundError`.
To keep the replaced child, assign it to another field before the save.
See [Removed and replaced children](../../reference/fields/association-fields.md#removed-and-replaced-children).
