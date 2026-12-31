---
table: persistence
order: 470
---
**An entity takes no `database` option**

`database=` or `provider=` on an entity raises `ConfigurationError` at class creation.
Reading an entity's `meta_.database` before `domain.init()` raises `AttributeError`.

---fix---

Remove `database=` and `provider=` from each entity.
Set `database` on the aggregate only.
`domain.init()` gives the entity its aggregate's database.
