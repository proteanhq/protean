---
table: domain-model
order: 410
---
**A projection with two identifier fields raises**

A non-abstract projection with more than one `identifier=True` field raises `NotSupportedError` when Protean creates the class or the domain registers it.

---fix---

Declare one identifier field built from both values, such as `json.dumps([customer_id, product_id])`.
Keep the two values as plain fields to filter on them.
See [`Projection`](../../reference/domain-elements/element-bases.md#projection).
