---
table: persistence
order: 350
---
**`stream_head_position` is now `category_head_position`**

Calling `stream_head_position` on the event store adapter raises `AttributeError`.

---fix---

Call `domain.event_store.category_head_position(category)`.
It returns `-1` for an empty category, and accepts `$all` and a stream name such as `user-1`.
