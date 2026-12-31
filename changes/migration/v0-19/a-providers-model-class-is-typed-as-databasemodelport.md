---
table: adapter-authors
order: 160
---
**A provider's model class is typed as `DatabaseModelPort`**

mypy reports an incompatible override on a `dao_for()` typed with `type[DatabaseModel]`, `has no attribute` on a DAO that reads `meta_` through `self.database_model_cls`, and `[arg-type]` or `[union-attr]` on code that assumes an entity.

---fix---

Annotate `model_cls` as `type[DatabaseModelPort]`.
Declare the concrete model class on the DAO (`database_model_cls: type[MyModel]`).
Type `from_entity()` as taking <code>Entity &#124; Projection</code>, and narrow the result of `to_entity()` with `isinstance()`.
