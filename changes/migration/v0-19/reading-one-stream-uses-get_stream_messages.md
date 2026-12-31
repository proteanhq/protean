---
table: persistence
order: 270
---
**Reading one stream uses `get_stream_messages`**

Calling `_read` on an event store adapter raises `AttributeError`.
A custom event store must implement `get_stream_messages`, `get_category_messages` and `get_all_messages`.

---fix---

Replace `_read("user-1", ...)` with `get_stream_messages(stream_name, position=0, limit=1000)`.
The read includes the row at `position`.
