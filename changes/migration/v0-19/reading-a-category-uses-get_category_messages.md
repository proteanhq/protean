---
table: persistence
order: 280
---
**Reading a category uses `get_category_messages`**

A read of category `user` on the memory store no longer returns the rows of `poweruser-1`.
The memory store raises `NotSupportedError` when `consumer_group_member` or `consumer_group_size` is given.

---fix---

Replace `_read("user", ...)` with `get_category_messages(category, position=0, limit=1000)`.
The read pages by `global_position` and includes the row at `position`.
