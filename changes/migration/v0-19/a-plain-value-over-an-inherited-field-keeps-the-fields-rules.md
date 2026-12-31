---
table: fields
order: 270
---
**A plain value over an inherited field keeps the field's rules**

A plain value with no annotation, such as `label = "x"` in the class body or on a plain mixin, now replaces only the default of an inherited field.
With Pydantic 2.13 and later, 0.18 dropped the field's other options, so `Child(label="abcdef")` passed over `label = String(max_length=3)`.
It now raises `ValidationError`.
A value [that the field does not take](../../reference/fields/defining-fields.md#plain-values-over-inherited-fields) raises `IncorrectUsageError` when Protean creates the class, or later when the annotation holds an unresolved name.
A mixin listed after a base replaces a default that the base took from another mixin, where 0.18 kept the base's default.

---fix---

Give the field a value that it accepts.
For other rules, declare the field on the subclass with its annotation, as in `label: str = field(default="abcdef", max_length=6)`.
For a `list`, `dict` or `set`, use <code>tags: list[str] = field(default_factory=lambda: ["a"])</code>.
Rename a function or a class that has the name of a field.
Replace a Pydantic `Field(...)` with its plain value.
Remove a value over a child field, a `timestamp()` field or an identifier.
To keep the default of the earlier mixin, set it in the body of the subclass.
