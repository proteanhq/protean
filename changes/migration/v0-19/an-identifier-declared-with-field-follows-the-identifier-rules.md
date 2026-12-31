---
table: fields
order: 60
---
**An identifier declared with `field()` follows the identifier rules**

`field(identifier=True)` raises `IncorrectUsageError` when Protean creates the class for an annotation other than `str`, `int` or `uuid.UUID`, for `None` in the annotation, or for a `default`.
Protean no longer generates its value: the constructor and `_create_new()` raise `ValidationError` without it.

---fix---

Annotate the identifier as `str`, `int` or `uuid.UUID` with no `None`, and remove the `default`.
Pass the value, or give the field a `default_factory` that returns a new identity.
See [the identifier rules](../../reference/fields/arguments.md#identifiers-declared-with-field).
