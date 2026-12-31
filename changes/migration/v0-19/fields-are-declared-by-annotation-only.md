---
table: fields
---
**Fields are declared by annotation only**

Importing `String`, `Text`, `Integer`, `Float`, `Decimal`, `Boolean`, `Date`, `DateTime`, `List`, `Dict`, `Status`, `Auto`, `Identifier`, `HasMany`, `HasOne`, `Reference`, `Field` or `FieldBase` from `protean.fields` raises `ImportError`.

---fix---

Run `protean upgrade <path>`, then change by hand each form it lists.
See [The type-named field functions are removed](#the-type-named-field-functions-are-removed).
