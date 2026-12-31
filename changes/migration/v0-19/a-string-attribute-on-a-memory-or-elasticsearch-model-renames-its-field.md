---
table: persistence
order: 710
---
**A string attribute on a memory or Elasticsearch model renames its field**

On a model with `database_type="memory"` or `"elasticsearch"`, a class attribute such as `name = "full_name"` [renames the stored field](../../reference/domain-elements/element-bases.md#renamed-columns) `name` to `full_name`.
Protean removes the attribute from the class.

---fix---

Remove each string attribute that is not meant as a rename.
