---
table: persistence
order: 380
---
**A memory event store write survives a Unit of Work rollback**

On the memory event store, a message appended inside a Unit of Work that then raises [stays in the store](../../reference/guarantees.md#event-store-exceptions).
A test that counts events or commands after a rollback counts them too.

---fix---

Change the expected count to the one Message DB gives.
Read rows through `domain.event_store._adapter` with `get_stream_messages`, `get_category_messages` or `get_all_messages`.
