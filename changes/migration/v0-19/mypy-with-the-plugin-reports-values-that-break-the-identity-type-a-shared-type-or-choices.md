---
table: domain-model
---
**mypy with the plugin reports values that break the identity type, a shared type or `choices`**

With `protean.ext.mypy_plugin` enabled, mypy gives the `id` that Protean adds the type of the domain's `identity_type`.
In 0.18 the type was always `str`.
mypy also reports an `auto()` field whose annotation does not match the `identity_type`.
A field annotated with a shared type, such as `OrderId` from `type OrderId = str`, has that shared type unless its `choices` list gives it a `Literal` type.
mypy reports a value read from a field of one shared type and given to a field of another.
It reports a plain `str` given to a variable, a return value or a function argument that is annotated with a shared type.
A variable with no annotation takes the type of the field it is read from. When that is a shared type, mypy also reports a plain value given to the variable later.
A `choices` list written in a field's own `field()` call gives the field a `Literal` type when every item is a `str`, `int` or `bool` literal of the annotated type.
For a field with a `Literal` type, mypy reports a value outside the list and a `str` variable given to the field.
The field keeps its annotated type when the list is held in a name or is inside a shared type.

---fix---

Annotate an `auto()` field with the type that the error names.
Pass a value of the shared type that the field names.
Annotate a function argument or a variable that takes any string as `str`.
Give a field with `choices` one of its values, and annotate a variable that holds one with `Literal`.
The [type-checking reference](../../reference/type-checking/index.md#mypy-plugin) describes each check.
