---
table: persistence
order: 520
---
**A loaded single child is unchanged**

Saving a loaded aggregate that has a single child field, such as <code>badge: Badge &#124; None</code>, no change and no raised event [writes nothing](../../reference/fields/association-fields.md#saving-child-entities) and leaves `_version` as it was.

---fix---

Change a field on the aggregate before the save to advance `_version` or keep the version check.
Change a field on that child to rewrite it.
