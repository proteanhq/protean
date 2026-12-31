---
table: server
order: 180
---
**Broker `read()` takes `limit`**

Passing `no_of_messages=` to a broker's `read()` fails.

---fix---

Rename the argument to `limit`: `broker.read("orders", "billing", limit=10)`.
