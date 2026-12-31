---
table: fields
order: 110
---
**A field on the element replaces a plain mixin's default**

With `note: str = "hi"` on a plain mixin, <code>note: str &#124; None = None</code> on the element class now gives `None`, where 0.18 gave `"hi"`.
With `note: str = field()` on the element class, a call without `note` raises `ValidationError`.

---fix---

To keep the mixin's default, repeat it on the element class, as in `note: str = field(default="hi")`.
See [the rules for a mixin's default](../../reference/fields/defining-fields.md#plain-type-style).
