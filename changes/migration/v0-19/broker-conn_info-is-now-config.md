---
table: adapter-authors
order: 340
---
**Broker `conn_info` is now `config`**

A custom broker adapter that reads `self.conn_info` raises `AttributeError`.

---fix---

Take `config` in `__init__` in place of `conn_info`, and read the settings from `self.config`.
