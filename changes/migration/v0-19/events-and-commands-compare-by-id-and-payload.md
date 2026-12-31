---
table: domain-model
order: 570
---
**Events and commands compare by id and payload**

Two events or commands compare equal only with the same class, message id and payload, so `PlaceOrder(order_id="1") == PlaceOrder(order_id="2")` is `False`.
`hash()` raises on a payload JSON cannot encode.

---fix---

Compare `_metadata.headers.id` to match messages by id alone.
See [Messages](../../reference/domain-elements/element-bases.md#messages).
