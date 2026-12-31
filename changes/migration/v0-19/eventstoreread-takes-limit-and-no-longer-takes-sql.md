---
table: persistence
order: 340
---
**`EventStore.read` takes `limit` and no longer takes `sql`**

`domain.event_store.read()` raises `TypeError` on the old row-count keyword.
A positional call such as `read("user-1", None, 5)` now passes `None` as `position`.

---fix---

Pass `position` and `limit` by keyword: `domain.event_store.read("user-1", position=5, limit=20)`.
