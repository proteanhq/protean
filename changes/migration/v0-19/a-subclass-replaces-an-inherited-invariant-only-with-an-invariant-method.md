---
table: domain-model
order: 520
---
**A subclass replaces an inherited invariant only with an `@invariant` method**

A plain method with the name of an inherited invariant raises `IncorrectUsageError` when Protean registers the class.
An `@invariant` method of that name now replaces the parent's rule.

---fix---

Rename the subclass method to keep the parent's rule.
Mark it with `@invariant.pre` or `@invariant.post` to replace the rule.
In a value object, use `@invariant.post`.
See [Inherited invariants](../../reference/domain-elements/element-bases.md#inherited-invariants).
