---
table: persistence
order: 80
---
**A lost `save_if_absent` key with events raises on the memory adapter**

On the memory adapter, a `save_if_absent()` inside a Unit of Work whose unique key another session took raises `ExpectedVersionError` at the next flush when the aggregate holds events.
The Unit of Work rolls back.

---fix---

Catch `ExpectedVersionError` for a lost unique key too, and stop looking for such a row in `dropped_rows`.
See [Conflicts at commit](../../reference/adapters/database/memory.md#conflicts-at-commit).
