---
table: persistence
order: 310
---
**Event store `_stream_identifiers` is now `stream_ids`**

Calling `_stream_identifiers(category)` on an event store adapter raises `AttributeError`.

---fix---

Call `stream_ids(category)` on the adapter, and rename the method in a custom event store.
It returns the ID part of each stream in the category.
