---
table: persistence
order: 550
---
**A save removes children from a list field before it writes edited ones**

A save of a child list field [deletes, then edits, then adds](../../reference/fields/association-fields.md#order-of-writes-in-a-list).
An edited child can take a `unique=True` value from a child that the save deletes from the same field of the same parent object, where 0.18 raised on a SQL database.
A child edited and assigned again is saved once.
On a SQL database, an edited child that takes a value from a later child raises the unique-constraint error, where 0.18 could store both.
When the unique field holds a value object, the save raises `ValidationError` on every database.

---fix---

Merge the two saves if your code saves the removal first to free the value for a child in the same field of the same parent object.
Otherwise, keep the two saves.
When an edited child takes a value from a later child, change the later child and save the aggregate, then change the other child and save again.
