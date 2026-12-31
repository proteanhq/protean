---
table: persistence
order: 570
---
**A fact event holds the stored timestamps of child entities**

The fact event of a state-stored aggregate holds the stored timestamps of its child entities.
In 0.18, a new child held `None` in these fields, and an edited child held the time of its previous save.
The save does not store a change that an [event enricher](../../reference/fields/association-fields.md#child-entities-in-a-fact-event) makes to a child entity.
When the save of a child or the enricher raises, no fact event is stored for that save.

---fix---

Remove code in a fact event consumer that expects `None` or the previous value in these fields.
Move a change to a child entity out of an event enricher into the method that changes the aggregate.
When the save of a child entity or the enricher raises, repeat `repository.add()` with the same object to raise the fact event.
