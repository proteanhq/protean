---
table: persistence
order: 260
---
**Event store `_write` is now `write_message`**

Calling `_write` on an event store adapter raises `AttributeError`.
With a SQL event store that shares the `default` database, `domain.process(command, asynchronous=True)` inside a Unit of Work returns `None`.

---fix---

Call `write_message` with the same arguments, and rename the method in a custom event store.
Handle a `None` return from `write_message`, `append` or `domain.process()` inside a Unit of Work.
