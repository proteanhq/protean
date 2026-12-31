---
table: server
order: 120
---
**Import `Caches` from `protean.infra`**

Importing `Caches` from `protean.adapters.cache` raises `ImportError`.

---fix---

Import it with `from protean.infra import Caches`.
