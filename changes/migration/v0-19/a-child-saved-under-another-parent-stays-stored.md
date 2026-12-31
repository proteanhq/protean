---
table: domain-model
order: 200
---
**A child saved under another parent stays stored**

A stored child taken out of one parent and assigned to a single child field of another parent in the same aggregate stays stored when it no longer holds its link to the old parent.
In 0.18, the save deleted the child without an error or raised `ObjectNotFoundError`.

---fix---

Remove code that worked around the lost child or the error, such as a second save that adds the child again.
Where you relied on the save to delete the child, set the new parent's field to `None` before the save.
The [relationships guide](../domain-definition/relationships.md#entities-saved-under-another-parent) lists the moves that leave the old link in place.
