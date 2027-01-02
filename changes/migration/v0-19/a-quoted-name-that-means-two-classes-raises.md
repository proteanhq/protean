---
table: fields
---
**A quoted name that means two classes raises**

A `type` statement can quote a class name, as in `type Places = list["Address"]`.
When the module of the statement and the code that uses `Places` bind `Address` to different classes, the class statement or `domain.init()` raises `IncorrectUsageError`.
The return annotation of a `@computed` method follows the same rule.

---fix---

Rename one of the two classes.
After a rename, import the class that the statement quotes into the module that uses `Places`, unless the domain registers that class.
When one class comes from a package, write `from sdk import Address as SdkAddress` beside `from shared import Address`.
[Quoted names in a shared type](../../reference/fields/defining-fields.md#quoted-names-in-a-shared-type) lists the places that Protean searches.
