---
table: persistence
order: 300
---
**The last message has one method per scope**

Calling `_read_last_message(stream_name)` on an event store adapter raises `AttributeError`.

---fix---

Call `get_last_stream_message("user-1")` for a stream, `get_last_category_message("user")` for a category, or `get_last_message()` for `$all`.
Each returns the raw row with the highest position, or `None`.
A custom event store implements all three.
