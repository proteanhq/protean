---
table: domain-model
order: 440
---
**Construction takes keyword arguments only**

Passing a positional argument of any type to an aggregate, entity, value object, command, event, query, projection, process manager or `DAO.create()` raises `TypeError`.

---fix---

Merge dicts with <code>&#124;</code> and unpack the result, as in <code>Order(**(template &#124; {"status": "PLACED"}))</code>.
Build a message from another message's `payload` with `from_dict` in [rebuild mode](../../reference/domain-elements/object-model.md#rebuild-mode): `PlaceOrder.from_dict({**command.payload, "_metadata": metadata}, rebuild=True)`.
