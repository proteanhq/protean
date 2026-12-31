---
table: domain-model
order: 470
---
**An empty single child field of an event-sourced aggregate reads `None`**

On an event-sourced aggregate or one of its entities, a single child field, such as <code>shipment: Shipment &#124; None</code>, with no child reads `None` in place of `[]`, the same as on an aggregate that is not event-sourced.
A child list field with no children still reads `[]`.

---fix---

Test the field with `is None` in place of a comparison with `[]` or a list method.
A truth test such as `if order.shipment:` needs no change.
