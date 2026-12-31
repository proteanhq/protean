---
table: domain-model
order: 380
---
**Commands, events, queries and projections reject `@invariant` methods**

A command, event, query or projection that defines or inherits an `@invariant.pre` or `@invariant.post` method raises `IncorrectUsageError` when Python creates the class.

---fix---

Move a single-field rule into a field constraint, such as `quantity: int = field(min_value=1)`, or `validators=[...]`.
Move a rule across fields into the handler, aggregate, query handler or projector that acts on the class.
See [Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation).
