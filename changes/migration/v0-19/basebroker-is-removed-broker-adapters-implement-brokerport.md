---
table: adapter-authors
order: 360
---
**`BaseBroker` is removed, and broker adapters implement `BrokerPort`**

Importing `BaseBroker` or `OperationState` from `protean.port.broker` raises `ImportError`.
`has_capability()`, `has_all_capabilities()` and `has_any_capability()` on a broker raise `AttributeError`.

---fix---

Test `flag in broker.capabilities` for one flag or all flags of a set, and `broker.capabilities & flags` for any of them.
A custom broker subclasses `BrokerPort` and sets `name`, `domain` and `config` in its own `__init__`.
