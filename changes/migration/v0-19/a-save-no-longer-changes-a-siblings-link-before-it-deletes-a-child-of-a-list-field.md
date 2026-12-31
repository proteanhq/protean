---
table: persistence
order: 560
---
**A save no longer changes a sibling's link before it deletes a child of a list field**

This applies when you added a foreign key from a child in a list field to another child of the field, such as from `chair.next_id` to `chair.id`, or to an entity stored under that child.
A save that removes a child and changes an edited child's link to it raises the foreign key error, or `ObjectNotFoundError` with [`ON DELETE CASCADE`](../../reference/fields/association-fields.md#foreign-keys-you-add).
In 0.18, the save stored both changes.
With `ON DELETE SET NULL`, it still does.

---fix---

Change the link and save the aggregate, then remove the child and save again.
On PostgreSQL, you can keep one save when the constraint has no `ON DELETE` action.
Make the constraint deferred, as in `ALTER TABLE chair ALTER CONSTRAINT chair_next_id_fkey DEFERRABLE INITIALLY DEFERRED`.
