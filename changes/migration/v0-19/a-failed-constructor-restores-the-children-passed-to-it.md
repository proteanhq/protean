---
table: persistence
order: 620
---
**A failed constructor restores the children passed to it**

When a constructor of an aggregate or entity raises, each child passed to it [gets back its earlier state](../../reference/fields/association-fields.md#failed-constructor), so a child of another aggregate stays with that aggregate.
In 0.18, the child could point to the refused parent.
A later `ValidationError` from an invariant of that child has the name of the aggregate's class as its `location`, where 0.18 could give the child's class.

---fix---

Remove code that adds the child back to its aggregate after a failed constructor.
Check for the aggregate's name where code reads the `location` of such an error.
