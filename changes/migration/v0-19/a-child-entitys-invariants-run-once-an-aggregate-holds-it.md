---
table: domain-model
order: 160
---
**A child entity's invariants run once an aggregate holds it**

Building or changing an entity that has not joined an aggregate runs none of its `@invariant` methods.
When it joins, a failed one raises `ValidationError` with the aggregate's class as `location` and the key the invariant raises, such as `code` in place of `badge.code` for `badge={...}`.
An entity saved through its own repository can store a value that breaks an invariant, and loading the aggregate then raises `ValidationError`.
An `@apply` method that appends a child to a new entity checks the rules of the entity's child field in replay too, so an old event can fail a rule tightened later.

---fix---

Add the entity to its aggregate in a test that expects an invariant to raise.
Move an `except ValidationError` from the entity's constructor to the call that adds the entity.
Read the key the invariant raises in `messages`.
Change an entity through its aggregate in place of its own repository.
Keep a rule on a child's own child field wide enough for the stored events, or move the rule to an `@invariant.post` method.
See [Invariants of an entity before it joins](../../reference/domain-elements/element-bases.md#invariants-before-an-entity-joins), the [checks of a child field](../../reference/fields/association-fields.md#options) and the [errors of `from_dict`](../../reference/domain-elements/object-model.md#one-error-for-the-whole-tree).
