---
table: server
order: 150
---
**`Brokers` moved to `protean.infra`**

`from protean.adapters.broker import Brokers` raises `ImportError`.

---fix---

Import `Brokers` from `protean.infra`.
