---
table: domain-model
order: 250
---
**An inner `class Meta:` raises `ConfigurationError`**

An element class that declares an inner `class Meta:` raises `ConfigurationError`.
The check runs on every class statement, including a subclass of `ElasticsearchModel`.

---fix---

Move each option to a class keyword, as in `class Ledger(Aggregate, limit=50):`.
An Elasticsearch model keeps its inner `class Index:`.
See [Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation).
