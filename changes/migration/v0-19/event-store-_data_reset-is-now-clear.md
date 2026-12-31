---
table: persistence
order: 320
---
**Event store `_data_reset` is now `clear`**

A test fixture that calls `_data_reset()` on the event store adapter raises `AttributeError`.

---fix---

Call `domain.event_store.clear()`.
`DomainFixture` already calls it.
