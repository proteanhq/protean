---
table: fields
order: 210
---
**A field default of the wrong type raises**

A default that the field rejects raises `IncorrectUsageError` when Protean creates the class.
Protean does not check the default of a field function, such as `Integer(default="zz")`.
A `default_factory` that returns such a value raises `ValidationError` keyed on the field name when the object is created.
A `str` field with `sanitize=True` stores its default sanitized.

---fix---

Give each default the field's type, as in `code: str = "5"`, `day: date = field(default_factory=date.today)` and `ref: str = field(default_factory=lambda: str(uuid4()))`.
Declare a field with a `None` default as <code>note: str &#124; None = None</code>.
See [`default`](../../reference/fields/arguments.md#default).
