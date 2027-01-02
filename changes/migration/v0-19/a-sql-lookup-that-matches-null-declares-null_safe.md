---
table: adapter-authors
---
**A SQL lookup that matches `NULL` declares `null_safe`**

With a custom SQL lookup that matches a `NULL` column, such as one that renders `IS DISTINCT FROM`, `filter()` and `exclude()` both return the row that holds `NULL`.

---fix---

Set `null_safe = True` on the lookup class.
[Write a database adapter](../write-an-adapter/database.md#lookups-that-match-an-unset-field) shows the attribute.
