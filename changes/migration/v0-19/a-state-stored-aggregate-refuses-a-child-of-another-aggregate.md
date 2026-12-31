---
table: domain-model
order: 210
---
**A state-stored aggregate refuses a child of another aggregate**

Linking a child under a parent outside the aggregate object that holds the child raises `IncorrectUsageError`.
A copy of an aggregate and a second load of it count as other aggregates, and a removed child still belongs to its aggregate.
In 0.18, an assignment, a constructor and `add_<field>()` moved the child and left it in the old aggregate's field.
`append` and `extend` changed the list in memory only, and `+=` could leave the child unsaved under the new parent.

---fix---

Call `remove` on the child list of the old aggregate, or set its single child field to `None`.
Then add a new child built from the values of the old one, with new nested children, and leave out the old identities.
To move a child inside one aggregate, follow the steps in [Move an entity to another parent](../domain-definition/relationships.md#entities-saved-under-another-parent).
In place of a child from a second load of the aggregate, use the child of the object you change.
In code that retries after a `UnitOfWork` rolls back, build a new child for each attempt.
[Entities of another aggregate](../../reference/fields/association-fields.md#entities-of-another-aggregate) lists the calls that raise.
