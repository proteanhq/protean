---
table: server
order: 250
---
**Broker `_data_reset()` is now `clear()`**

Test cleanup that calls `_data_reset()` on a broker raises `AttributeError`.

---fix---

Call `clear()` on each broker.
A custom adapter implements `clear()` in place of `_data_reset()`.
