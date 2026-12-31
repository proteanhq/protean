---
table: domain-model
order: 560
---
**An aggregate or entity that names a replaced entity raises at `domain.init()`**

When a later entity of the same name replaces an entity class, `domain.init()` raises one `ConfigurationError` that lists each field, field annotation or option of an aggregate or entity that holds the replaced entity.
`Domain.check()` raises the same error.
A reference to a replaced class of another element type keeps the replaced class.

---fix---

Delete the earlier class statement, or declare the class that names it after the later class.
A string reference such as `list["LineItem"]` names the class the registry holds.
