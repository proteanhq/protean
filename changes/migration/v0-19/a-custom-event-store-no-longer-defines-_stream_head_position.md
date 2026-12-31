---
table: adapter-authors
order: 240
---
**A custom event store no longer defines `_stream_head_position`**

Protean no longer calls `_stream_head_position` on an event store adapter.
Calling it raises `AttributeError`.

---fix---

Delete `_stream_head_position` from a custom event store.
Call `domain.event_store.category_head_position(category)` where code called `_stream_head_position`.
