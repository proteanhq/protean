---
table: fields
order: 90
---
**A plain type annotation builds a Protean field**

A plain annotation, such as `name: str`, builds a Protean field.
A `str` field with no <code>&#124; None</code> refuses `""`, and an `int` or `float` field refuses `True` and `False`.

---fix---

Declare `field(min_length=0)` or <code>str &#124; None</code> where `""` is valid.
Convert a flag before you pass it to a number field, as in `int(is_enabled)`.
See [Annotations and `field()`](../../reference/fields/defining-fields.md#plain-type-style).
