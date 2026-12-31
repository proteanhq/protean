---
table: persistence
order: 120
---
**A unique field with a stored name rejects a duplicate**

Adding a second aggregate with a taken value in a `unique=True` field that has a [stored name of its own](../../reference/domain-elements/element-bases.md#renamed-columns) raises `ValidationError` keyed on the field name, on [every provider](../../reference/fields/arguments.md#unique).
In 0.18, with `referenced_as`, SQL databases raised `TransactionError`, and memory and Elasticsearch stored the duplicate.

---fix---

Catch `ValidationError` in place of `TransactionError` to detect a duplicate.
Expect it on the second save in tests on the memory and Elasticsearch providers.
