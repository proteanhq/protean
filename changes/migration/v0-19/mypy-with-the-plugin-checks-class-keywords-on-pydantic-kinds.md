---
table: domain-model
order: 290
---
**mypy with the plugin checks class keywords on Pydantic kinds**

With `protean.ext.mypy_plugin` enabled, mypy reports a misspelt class keyword on an aggregate, entity, value object, command, event, query, projection or process manager as `[call-arg]`, and a value of the wrong type as `[arg-type]`.

---fix---

Fix the keyword the error names.
The [type-checking reference](../../reference/type-checking/index.md#class-keywords) lists the keywords the plugin leaves unchecked.
