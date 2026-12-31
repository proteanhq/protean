---
table: fields
order: 100
---
**A rewritten field on a plain mixin becomes a field of the element**

Protean 0.18 builds no field from a field function on a plain mixin, a class that is neither a Protean element nor a Pydantic model.
`protean upgrade` rewrites `title = String(required=True)` there as `title: str`.
`class Memo(NoteMixin, Aggregate)` then has the field, and `Memo()` raises `ValidationError` without a value for a required one.
A field declared `field(identifier=True)` replaces the added `id`.

---fix---

Delete the declaration from the mixin where the element must not have the field.
Where you keep it, add the field's column to the element's table, and pass each required field.
See [the rules for a mixin's `field()`](../../reference/fields/defining-fields.md#plain-type-style).
