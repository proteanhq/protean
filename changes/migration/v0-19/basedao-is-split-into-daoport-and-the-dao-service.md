---
table: adapter-authors
order: 60
---
**`BaseDAO` is split into `DAOPort` and the `DAO` service**

Importing `BaseDAO` from `protean.port.dao` raises `ImportError`.
A repository's DAO is the `DAO` service from `protean.infra.dao`, which drops the underscore from `_update_all`, `_delete_all`, `_claim`, `_delete_top`, `_apply_pre_persist_hooks` and `_flush`.

---fix---

Call the public names and pass `update_all` its values as a dict.
Reach the adapter DAO as `dao._adapter`.
An adapter author implements `DAOPort` with a `session` first argument and adds `new_session()`, `commit()` and `rollback()` to the provider.
