---
table: persistence
order: 330
---
**`MessageDBStore.client` is now `get_connection()`**

Reading `client` on the Message DB store raises `AttributeError`.

---fix---

Call `domain.event_store.get_connection()`.
It returns the same `MessageDB` client and opens the connection pool on first use.
