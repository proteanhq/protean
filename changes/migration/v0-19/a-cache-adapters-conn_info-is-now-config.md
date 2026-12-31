---
table: adapter-authors
order: 140
---
**A cache adapter's `conn_info` is now `config`**

A cache adapter's constructor takes `(name, domain, config)` and keeps the `[caches.<name>]` table as `config`.
Reading `conn_info` on an adapter raises `AttributeError`.

---fix---

Rename the constructor argument and the attribute to `config`, and leave the table unchanged.
Code outside the adapter reads `domain.caches[<name>]._adapter.config`.
