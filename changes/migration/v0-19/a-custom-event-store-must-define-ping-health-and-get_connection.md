---
table: adapter-authors
order: 260
---
**A custom event store must define `ping()`, `health()` and `get_connection()`**

A custom event store that lacks `ping()`, `health()` or `get_connection()` raises `ConfigurationError` that names the missing methods at `domain.init()`.
Creating an instance directly raises `TypeError`.
The `/readyz` event store check calls `ping()`.

---fix---

Define `ping()` to return `True` or `False` without raising.
Return `EventStoreHealth(reachable=self.ping(), pool=...)` from `health()`, and the native client or `None` from `get_connection()`.
