---
table: adapter-authors
order: 250
---
**An event store takes `(name, domain, config)` and keeps `config`**

Protean builds an event store with `(name, domain, config)` and the name `default`.
A custom event store with the old `(domain, conn_info)` constructor fails when the domain builds it.

---fix---

Take `(name, domain, config)` in `__init__`, set `self.name`, `self.domain` and `self.config`, and read settings from `self.config` in place of `self.conn_info`.
