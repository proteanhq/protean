---
table: adapter-authors
order: 310
---
**Broker `_ensure_group()` is now `create_group()`**

A custom adapter that defines `_ensure_group(group_name, stream=None)` no longer matches the `BrokerPort` hook.

---fix---

Implement `create_group(stream, consumer_group)`.
The stream is the first argument, and both arguments are required.
