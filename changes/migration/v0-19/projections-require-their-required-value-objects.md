---
table: domain-model
order: 400
---
**Projections require their required value objects**

A projection created without a value for a required value object field, such as `price: Price`, raises `ValidationError` keyed on the field name.
A column name such as `price_amount` raises `ValidationError`, as [A value object field takes only a value object](#a-value-object-field-takes-only-a-value-object) describes.

---fix---

Pass the value object when the projector constructs the projection.
When the value is not known at construction, declare the field as <code>price: Price &#124; None = None</code>.
See [`Projection`](../../reference/domain-elements/element-bases.md#projection).
