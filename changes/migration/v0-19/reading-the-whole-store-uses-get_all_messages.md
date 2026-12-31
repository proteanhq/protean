---
table: persistence
order: 290
---
**Reading the whole store uses `get_all_messages`**

Calling `_read("$all")` on an event store adapter raises `AttributeError`.

---fix---

Call `get_all_messages(position=0, limit=1000)`.
It takes no stream name, pages by `global_position` and includes the row at `position`.
