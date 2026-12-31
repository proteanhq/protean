---
table: cli
order: 160
---
**`protean check` no longer reports `VALUE_OBJECT_MUTABLE_FIELD`**

`protean check` reports no finding for a list, dict or set field on a value object, because [these fields refuse in-place changes](#list-dict-and-set-values-of-value-objects-and-messages-refuse-in-place-changes).
A run whose only findings were this warning exits `0`.
`DiagnosticCode.VALUE_OBJECT_MUTABLE_FIELD` raises `AttributeError`.

---fix---

Remove code that reads `DiagnosticCode.VALUE_OBJECT_MUTABLE_FIELD`.
Keep or delete a `suppress_checks` or `[lint.suppressions]` entry that names the code.
The domain initializes with or without the entry.
