# Simple fields

Field functions for common scalar types. Each one returns a `FieldSpec` and
accepts keyword arguments for validation constraints such as `required`,
`max_length`, `min_value` and `choices`. `auto()` is the exception: it takes
the options of `field()` apart from `default` and `default_factory`, which
raise `TypeError`, and returns a `field()` declaration.

See the [Simple Fields reference](../../reference/fields/simple-fields.md) for
examples and [Field Arguments](../../reference/fields/arguments.md) for all
available keyword arguments.

::: protean.fields.simple.String

---

::: protean.fields.simple.Text

---

::: protean.fields.simple.Integer

---

::: protean.fields.simple.Float

---

::: protean.fields.simple.Decimal

---

::: protean.fields.simple.Boolean

---

::: protean.fields.simple.Date

---

::: protean.fields.simple.DateTime

---

::: protean.fields.simple.Identifier

---

::: protean.fields.simple.Auto

---

::: protean.fields.simple.auto

---

::: protean.fields.simple.Status

---

::: protean.fields.simple.Custom
